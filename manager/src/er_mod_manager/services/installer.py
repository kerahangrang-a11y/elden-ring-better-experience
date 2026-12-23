from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from er_mod_manager.protocols import (
    ProtocolKind,
    load_document,
    validate_data,
)
from er_mod_manager.services.activations import (
    RUNTIME_ACTIVATION_PATH,
    ActivationWriteResult,
    write_activation_snapshot,
)
from er_mod_manager.services.cache import artifact_cache_for
from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.plugins import build_plugin_registry
from er_mod_manager.services.profile_builder import file_sha256, write_managed_profile

PACK_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
SEMVER_PATTERN = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
INITIALIZER_FUNCTION_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
BLOCKING_PROCESSES = {"eldenring.exe", "me3.exe"}
LOCKED_PACK_IDS = frozenset({"eldenring-dlss"})


class PackInstallError(ValueError):
    """Raised when an increment pack cannot be planned or applied safely."""


class PackDependencyError(PackInstallError):
    """Raised when deleting a pack would break an installed V2 dependency."""


@dataclass(frozen=True)
class NativeActivation:
    path: str
    optional: bool = True
    delay_ms: int | None = None
    load_early: bool = False
    initializer_function: str | None = None


@dataclass(frozen=True)
class PackageActivation:
    id: str
    path: str


@dataclass(frozen=True)
class PlannedFile:
    member_name: str
    relative_path: str
    destination: Path
    size: int
    sha256: str
    action: str
    inherited_backup: str | None = None


@dataclass(frozen=True)
class PlannedRemoval:
    relative_path: str
    source: Path
    action: str
    original_backup: Path | None = None


@dataclass(frozen=True)
class InstallPlan:
    source: Path
    source_sha256: str
    pack_id: str
    name: str
    version: str
    enabled: bool
    files: tuple[PlannedFile, ...]
    removals: tuple[PlannedRemoval, ...]
    natives: tuple[NativeActivation, ...]
    packages: tuple[PackageActivation, ...]
    ledger_path: Path
    backup_root: Path
    generated_profile_path: Path


@dataclass(frozen=True)
class InstallResult:
    plan: InstallPlan
    ledger_path: Path
    generated_profile_path: Path
    generated_profile_sha256: str
    backup_run_dir: Path | None


@dataclass(frozen=True)
class PackDeletionResult:
    pack_id: str
    name: str
    removed_paths: tuple[Path, ...]
    ledger_path: Path
    generated_profile_path: Path
    generated_profile_sha256: str
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class _ZipMember:
    info: zipfile.ZipInfo
    relative_path: str
    size: int
    sha256: str


def _is_safe_relative_path(value: str) -> bool:
    if not value or "\\" in value or value.startswith("/") or ":" in value:
        return False
    return all(part not in ("", ".", "..") for part in value.split("/"))


def _normalize_natives(
    raw_natives: list[str],
    delay_ms: int | None,
    *,
    optional: bool = True,
    load_early: bool = False,
    initializer_function: str | None = None,
) -> tuple[NativeActivation, ...]:
    if delay_ms is not None:
        if not isinstance(delay_ms, int) or isinstance(delay_ms, bool):
            raise PackInstallError("delay-ms 必须是整数")
        if delay_ms < 0 or delay_ms > 600000:
            raise PackInstallError("delay-ms 必须在 0 到 600000 之间")
        if not raw_natives:
            raise PackInstallError("指定 delay-ms 时必须至少提供一个 --native")
    if delay_ms is not None and initializer_function:
        raise PackInstallError("delay-ms 与 initializer-function 不能同时设置")
    if initializer_function is not None and not INITIALIZER_FUNCTION_PATTERN.fullmatch(
        initializer_function
    ):
        raise PackInstallError(
            "initializer-function 必须是合法的 C 标识符，例如 unlock_the_fps_init"
        )

    activations: list[NativeActivation] = []
    seen: set[str] = set()
    for raw in raw_natives:
        normalized = raw.replace("\\", "/").strip()
        while normalized.startswith("./"):
            normalized = normalized[2:]
        if not _is_safe_relative_path(normalized):
            raise PackInstallError(f"native 路径不安全：{raw}")
        folded = normalized.casefold()
        allowed_native = (
            (normalized.startswith("mod/dll/") and folded.endswith(".dll"))
            or folded == "seamlesscoop/ersc.dll"
            or folded == "eldenringdlss/reshade64.asi"
        )
        if not allowed_native:
            raise PackInstallError(
                "native 必须位于 mod/dll/ 的 DLL、SeamlessCoop/ersc.dll "
                f"或 EldenRingDLSS/ReShade64.asi：{raw}"
            )
        key = normalized.casefold()
        if key in seen:
            raise PackInstallError(f"重复的 native：{normalized}")
        seen.add(key)
        activations.append(
            NativeActivation(
                path=normalized,
                optional=optional,
                delay_ms=delay_ms,
                load_early=load_early,
                initializer_function=initializer_function,
            )
        )
    return tuple(activations)


def _normalize_root_mappings(
    extra_roots: list[str] | None,
    root_mappings: list[str] | None,
) -> dict[str, str]:
    roots = {"mod": "mod"}
    supported = {
        "seamlesscoop": "SeamlessCoop",
        "eldenringdlss": "EldenRingDLSS",
        "bolus_patch": "bolus_patch",
    }
    for raw in extra_roots or []:
        normalized = raw.replace("\\", "/").strip().strip("/")
        canonical = supported.get(normalized.casefold())
        if canonical is None:
            raise PackInstallError(f"不支持额外安装根目录：{raw}")
        roots[canonical.casefold()] = canonical

    allowed_target_roots = {"mod", "seamlesscoop", "eldenringdlss", "bolus_patch"}
    for raw in root_mappings or []:
        if "=" not in raw:
            raise PackInstallError(f"根目录映射必须写成 源目录=目标目录：{raw}")
        source, target = (part.strip().replace("\\", "/").strip("/") for part in raw.split("=", 1))
        if (
            not source
            or "/" in source
            or not _is_safe_relative_path(target)
            or target.split("/", 1)[0].casefold() not in allowed_target_roots
        ):
            raise PackInstallError(f"不安全的根目录映射：{raw}")
        roots[source.casefold()] = target
    return roots


def _normalize_packages(raw_packages: list[str] | None) -> tuple[PackageActivation, ...]:
    activations: list[PackageActivation] = []
    seen_ids: set[str] = set()
    seen_paths: set[str] = set()
    root_names = {
        "mod": "mod",
        "seamlesscoop": "SeamlessCoop",
        "eldenringdlss": "EldenRingDLSS",
        "bolus_patch": "bolus_patch",
    }
    for raw in raw_packages or []:
        if "=" not in raw:
            raise PackInstallError(f"package 必须写成 id=路径：{raw}")
        package_id, raw_path = (part.strip() for part in raw.split("=", 1))
        if not PACK_ID_PATTERN.fullmatch(package_id):
            raise PackInstallError(f"package id 不符合协议：{package_id}")
        normalized = raw_path.replace("\\", "/").strip().strip("/")
        while normalized.startswith("./"):
            normalized = normalized[2:]
        if not _is_safe_relative_path(normalized):
            raise PackInstallError(f"package 路径不安全：{raw_path}")
        parts = normalized.split("/")
        canonical_root = root_names.get(parts[0].casefold())
        if canonical_root is None:
            raise PackInstallError(f"package 路径不在受控根目录内：{raw_path}")
        normalized = "/".join([canonical_root, *parts[1:]])
        path_key = normalized.casefold()
        if package_id in seen_ids or path_key in seen_paths:
            raise PackInstallError(f"重复的 package：{raw}")
        seen_ids.add(package_id)
        seen_paths.add(path_key)
        activations.append(PackageActivation(id=package_id, path=normalized))
    return tuple(activations)


def _map_zip_member(name: str, root_mappings: dict[str, str]) -> str | None:
    normalized = name.replace("\\", "/")
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if not parts:
        return None
    if any(part == ".." for part in parts):
        raise PackInstallError(f"zip 包含不安全路径：{name}")
    if any(":" in part for part in parts):
        raise PackInstallError(f"zip 包含盘符或非法字符：{name}")

    root_index: int | None = None
    target_root: str | None = None
    for index, part in enumerate(parts):
        matched = root_mappings.get(part.casefold())
        if matched is not None:
            root_index = index
            target_root = matched
            break
    if root_index is None or target_root is None:
        return None

    payload_parts = [*target_root.split("/"), *parts[root_index + 1 :]]
    if not parts[root_index + 1 :]:
        return None
    relative_path = "/".join(payload_parts)
    if not _is_safe_relative_path(relative_path):
        raise PackInstallError(f"zip 内路径无法安全映射：{name}")
    return relative_path


def _zip_member_is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0o170000
    return mode == 0o120000


def _sha256_stream(stream: Any) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
        size += len(chunk)
    return digest.hexdigest(), size


def _inspect_archive(
    source: Path,
    root_mappings: dict[str, str],
) -> tuple[str, tuple[_ZipMember, ...]]:
    if not source.is_file():
        raise PackInstallError(f"增量包不存在：{source}")
    source_sha256 = file_sha256(source)
    members: list[_ZipMember] = []
    seen_paths: dict[str, str] = {}

    try:
        with zipfile.ZipFile(source) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                if _zip_member_is_symlink(info):
                    raise PackInstallError(f"zip 包含符号链接，拒绝安装：{info.filename}")
                relative_path = _map_zip_member(info.filename, root_mappings)
                if relative_path is None:
                    continue
                key = relative_path.casefold()
                if key in seen_paths:
                    raise PackInstallError(
                        f"zip 内存在重复目标文件：{seen_paths[key]} 与 {relative_path}"
                    )
                seen_paths[key] = relative_path
                with archive.open(info) as stream:
                    sha256, size = _sha256_stream(stream)
                if size != info.file_size:
                    raise PackInstallError(f"zip 条目大小不一致：{info.filename}")
                members.append(
                    _ZipMember(
                        info=info,
                        relative_path=relative_path,
                        size=size,
                        sha256=sha256,
                    )
                )
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise PackInstallError(f"无法读取增量包：{exc}") from exc

    if not members:
        raise PackInstallError("增量包内没有可安装的受支持文件")

    members.sort(key=lambda member: member.relative_path.casefold())
    return source_sha256, tuple(members)


def _archive_plugin_manifest(
    source: Path,
    root_mappings: dict[str, str],
) -> dict[str, Any] | None:
    manifests: list[dict[str, Any]] = []
    try:
        with zipfile.ZipFile(source) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                relative_path = _map_zip_member(info.filename, root_mappings)
                if relative_path is None:
                    continue
                normalized = relative_path.replace("\\", "/")
                if not normalized.startswith("mod/plugins/"):
                    continue
                if Path(normalized).name.casefold() != "plugin.json":
                    continue
                try:
                    document = json.loads(archive.read(info).decode("utf-8-sig"))
                except (UnicodeError, json.JSONDecodeError) as exc:
                    raise PackInstallError(
                        f"插件清单无法解析：{relative_path}（{exc}）"
                    ) from exc
                if not isinstance(document, dict):
                    raise PackInstallError(f"插件清单不是 JSON 对象：{relative_path}")
                errors = validate_data(document, ProtocolKind.PLUGIN_MANIFEST)
                if errors:
                    raise PackInstallError(
                        f"插件清单无效：{relative_path}（{'；'.join(errors[:6])}）"
                    )
                manifests.append(document)
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise PackInstallError(f"无法读取插件清单：{exc}") from exc
    if len(manifests) > 1:
        raise PackInstallError("一个增量包只能包含一份协议 v2 插件清单")
    return manifests[0] if manifests else None


def _manifest_runtime_natives(
    manifest: dict[str, Any] | None,
) -> tuple[NativeActivation, ...]:
    if not isinstance(manifest, dict):
        return ()
    runtime = manifest.get("runtime")
    if not isinstance(runtime, dict):
        return ()
    raw_path = runtime.get("path")
    if not isinstance(raw_path, str) or not raw_path:
        return ()
    raw_delay = runtime.get("delay_ms")
    delay_ms = raw_delay if isinstance(raw_delay, int) and not isinstance(raw_delay, bool) else None
    initializer = runtime.get("initializer_function")
    normalized = raw_path.replace("\\", "/").removeprefix("mod/")
    return _normalize_natives(
        [f"mod/{normalized}"],
        delay_ms,
        optional=runtime.get("optional", True) is not False,
        load_early=runtime.get("load_early") is True,
        initializer_function=initializer if isinstance(initializer, str) else None,
    )


def _ledger_path(environment: EnvironmentSnapshot) -> Path:
    return environment.path("workspace_dir") / "state" / "installed-packs.json"


def _base_profile_name(base_profile: str) -> str:
    name = Path(base_profile).name
    if name != base_profile or not name.endswith(".me3"):
        raise PackInstallError("base-profile 必须是 me3 目录中的 .me3 文件名")
    return name


def _load_existing_ledger(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = load_document(path)
    errors = validate_data(data, ProtocolKind.INSTALL_LEDGER)
    if errors:
        raise PackInstallError("现有安装账本无效：" + "；".join(errors))
    return data


def build_install_plan(
    environment: EnvironmentSnapshot,
    source: Path,
    *,
    pack_id: str,
    name: str,
    version: str,
    native_paths: list[str] | None = None,
    native_optional: bool = True,
    delay_ms: int | None = None,
    load_early: bool = False,
    initializer_function: str | None = None,
    base_profile: str = "convergence.me3",
    extra_roots: list[str] | None = None,
    root_mappings: list[str] | None = None,
    package_specs: list[str] | None = None,
    switch_base_profile: bool = False,
    replace: bool = False,
) -> InstallPlan:
    source = Path(source).resolve()
    base_profile = _base_profile_name(base_profile)
    if not PACK_ID_PATTERN.fullmatch(pack_id):
        raise PackInstallError(f"pack id 不符合协议：{pack_id}")
    if not SEMVER_PATTERN.fullmatch(version):
        raise PackInstallError(f"版本号必须是语义化版本，例如 1.2.5：{version}")

    mappings = _normalize_root_mappings(extra_roots, root_mappings)
    source_sha256, members = _inspect_archive(source, mappings)
    manifest = _archive_plugin_manifest(source, mappings)
    package_inputs = list(package_specs or [])
    if not package_inputs and isinstance(manifest, dict):
        for item in manifest.get("packages", []):
            if not isinstance(item, dict):
                continue
            package_id = item.get("id")
            package_path = item.get("path")
            if isinstance(package_id, str) and isinstance(package_path, str):
                package_inputs.append(f"{package_id}={package_path}")
    packages = _normalize_packages(package_inputs)
    if native_paths or delay_ms is not None or load_early or initializer_function:
        natives = _normalize_natives(
            list(native_paths or []),
            delay_ms,
            optional=native_optional,
            load_early=load_early,
            initializer_function=initializer_function,
        )
    else:
        natives = _manifest_runtime_natives(manifest)

    if not environment.ready:
        missing = "、".join(status.label for status in environment.required_missing)
        raise PackInstallError(f"运行环境不完整，缺少：{missing}")

    game_dir = environment.path("game_dir")
    ledger_path = _ledger_path(environment)
    existing = _load_existing_ledger(ledger_path)
    existing_pack = None
    if existing:
        if existing["base_profile"] != base_profile and not switch_base_profile:
            raise PackInstallError(
                f"安装账本已绑定 base profile {existing['base_profile']}，不能改为 {base_profile}"
            )
        existing_pack = next((pack for pack in existing["packs"] if pack["id"] == pack_id), None)
        if existing_pack is not None and not replace:
            raise PackInstallError(f"安装账本中已存在 pack id：{pack_id}")
        if existing_pack is None and replace:
            raise PackInstallError(f"安装账本中没有可替换的 pack id：{pack_id}")

    target_enabled = (
        True
        if existing_pack is None
        else existing_pack.get("enabled", True) is not False
    )
    base_path = environment.path("me3_profiles_dir") / base_profile
    if not base_path.is_file():
        raise PackInstallError(f"base profile 不存在：{base_path}")

    hidden_root = environment.path("runtime_dir") / "disabled-packs" / pack_id
    target_root = game_dir if target_enabled else hidden_root
    backup_root = environment.path("runtime_dir") / "install-backups"
    planned_files: list[PlannedFile] = []
    planned_destinations: set[str] = set()
    existing_files = (
        {
            str(item["path"]).casefold(): item
            for item in existing_pack.get("files", [])
            if isinstance(item, dict) and isinstance(item.get("path"), str)
        }
        if existing_pack is not None
        else {}
    )
    for member in members:
        if member.relative_path.casefold() == RUNTIME_ACTIVATION_PATH.casefold():
            raise PackInstallError(
                f"路径由管理器运行时交接占用，插件包不能覆盖：{RUNTIME_ACTIVATION_PATH}"
            )
        game_destination = game_dir / member.relative_path
        destination = target_root / member.relative_path
        if destination.exists() and destination.is_dir():
            raise PackInstallError(f"目标位置是目录，无法覆盖：{destination}")
        if game_destination.exists() and game_destination.is_dir():
            raise PackInstallError(f"目标位置是目录，无法覆盖：{game_destination}")
        existing_file = existing_files.get(member.relative_path.casefold())
        inherited_backup: str | None = None
        if existing_file is not None:
            action = str(existing_file["action"])
            if action == "replaced":
                raw_backup = existing_file.get("backup")
                if not isinstance(raw_backup, str) or not raw_backup:
                    raise PackInstallError(
                        f"现有账本中的替换文件缺少原始备份：{member.relative_path}"
                    )
                inherited_backup = raw_backup
        else:
            action = "replaced" if game_destination.exists() else "created"
        planned_files.append(
            PlannedFile(
                member_name=member.info.filename,
                relative_path=member.relative_path,
                destination=destination,
                size=member.size,
                sha256=member.sha256,
                action=action,
                inherited_backup=inherited_backup,
            )
        )
        planned_destinations.add(member.relative_path.casefold())

    planned_removals: list[PlannedRemoval] = []
    if existing_pack is not None:
        for raw_item in existing_pack.get("files", []):
            if not isinstance(raw_item, dict) or not isinstance(raw_item.get("path"), str):
                continue
            relative_path = raw_item["path"]
            if relative_path.casefold() in planned_destinations:
                continue
            if not _is_safe_relative_path(relative_path):
                raise PackInstallError(f"旧版文件路径不安全，无法替换：{relative_path}")
            existing_source = target_root / relative_path
            action = str(raw_item["action"])
            if not existing_source.is_file():
                if action == "created":
                    continue
                raise PackInstallError(
                    f"旧版文件不存在，无法在替换时清理：{relative_path}"
                )
            original_backup: Path | None = None
            if action == "replaced":
                raw_backup = raw_item.get("backup")
                normalized_backup = (
                    raw_backup.replace("\\", "/")
                    if isinstance(raw_backup, str)
                    else ""
                )
                if not _is_safe_relative_path(normalized_backup):
                    raise PackInstallError(
                        f"旧版替换文件缺少可用的原始备份：{relative_path}"
                    )
                original_backup = backup_root / normalized_backup
                if not original_backup.is_file():
                    raise PackInstallError(
                        f"旧版替换文件的原始备份不存在：{original_backup}"
                    )
            planned_removals.append(
                PlannedRemoval(
                    relative_path=relative_path,
                    source=existing_source,
                    action=action,
                    original_backup=original_backup,
                )
            )

    validation_roots = (
        (target_root,)
        if target_enabled
        else (target_root, game_dir)
    )
    for native in natives:
        if (
            native.path.casefold() not in planned_destinations
            and not any((root / native.path).is_file() for root in validation_roots)
        ):
            raise PackInstallError(f"待激活 DLL 既不在此增量包内，也不存在于 Game：{native.path}")

    for package in packages:
        package_key = package.path.casefold()
        has_payload = any(
            key == package_key or key.startswith(package_key + "/") for key in planned_destinations
        )
        package_dir = target_root / package.path
        if package_dir.exists() and not package_dir.is_dir():
            raise PackInstallError(f"package 路径已被文件占用：{package_dir}")
        if not has_payload and not any(
            (root / package.path).is_dir() for root in validation_roots
        ):
            raise PackInstallError(f"package 路径既不在本增量包内，也不存在于 Game：{package.path}")

    generated_profile_path = (
        environment.path("generated_profiles_dir") / f"{Path(base_profile).stem}-managed.me3"
    )
    return InstallPlan(
        source=source,
        source_sha256=source_sha256,
        pack_id=pack_id,
        name=name,
        version=version,
        enabled=target_enabled,
        files=tuple(planned_files),
        removals=tuple(planned_removals),
        natives=natives,
        packages=packages,
        ledger_path=ledger_path,
        backup_root=backup_root,
        generated_profile_path=generated_profile_path,
    )


def _running_processes(names: set[str]) -> tuple[str, ...]:
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            errors="replace",
            creationflags=creation_flags,
            check=False,
        )
    except OSError:
        return ()
    if result.returncode != 0:
        return ()

    found: set[str] = set()
    for row in csv.reader(io.StringIO(result.stdout)):
        if row and row[0].casefold() in names:
            found.add(row[0].casefold())
    return tuple(sorted(found))


def running_game_processes() -> tuple[str, ...]:
    return _running_processes(BLOCKING_PROCESSES)


def is_game_process_running() -> bool:
    return "eldenring.exe" in _running_processes({"eldenring.exe"})


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _rollback_committed(committed: list[tuple[Path, Path | None]]) -> None:
    for destination, backup in reversed(committed):
        if backup is not None and backup.exists():
            os.replace(backup, destination)
        else:
            destination.unlink(missing_ok=True)


def _write_ledger_atomic(path: Path, ledger: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_ledger = path.with_name(f".{path.name}.tmp")
    temp_ledger.write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(temp_ledger, path)


def rebuild_managed_profile(environment: EnvironmentSnapshot) -> tuple[Path, str]:
    ledger_path = _ledger_path(environment)
    ledger = _load_existing_ledger(ledger_path)
    if not ledger:
        raise PackInstallError(f"安装账本不存在：{ledger_path}")

    profile_path, profile_sha256, _activation = _write_profile_outputs(
        environment,
        ledger,
    )
    ledger["generated_profile"] = {
        "file_name": profile_path.name,
        "sha256": profile_sha256,
    }
    errors = validate_data(ledger, ProtocolKind.INSTALL_LEDGER)
    if errors:
        raise PackInstallError("重建后的安装账本无效：" + "；".join(errors))
    _write_ledger_atomic(ledger_path, ledger)
    return profile_path, profile_sha256


def load_pack_ledger(environment: EnvironmentSnapshot) -> dict[str, Any] | None:
    path = _ledger_path(environment)
    if not path.exists():
        return None
    return _load_existing_ledger(path)


def set_pack_enabled(
    environment: EnvironmentSnapshot,
    pack_id: str,
    enabled: bool,
    *,
    process_checker: Callable[[], tuple[str, ...]] = running_game_processes,
) -> tuple[dict[str, Any], Path, str]:
    ledger_path = _ledger_path(environment)
    ledger = _load_existing_ledger(ledger_path)
    if not ledger:
        raise PackInstallError(f"安装账本不存在：{ledger_path}")

    pack = next((item for item in ledger["packs"] if item["id"] == pack_id), None)
    if pack is None:
        raise PackInstallError(f"安装账本中没有插件：{pack_id}")
    if not enabled and (pack.get("locked") is True or pack_id in LOCKED_PACK_IDS):
        raise PackInstallError(f"插件为固定启用项，不能停用：{pack_id}")

    current_enabled = pack.get("enabled", True) is not False
    if current_enabled == enabled:
        pack["enabled"] = enabled
        profile_path, profile_sha256, _activation = _write_profile_outputs(
            environment,
            ledger,
        )
        ledger["generated_profile"] = {
            "file_name": profile_path.name,
            "sha256": profile_sha256,
        }
        errors = validate_data(ledger, ProtocolKind.INSTALL_LEDGER)
        if errors:
            raise PackInstallError("更新启用状态后的安装账本无效：" + "；".join(errors))
        _write_ledger_atomic(ledger_path, ledger)
        return ledger, profile_path, profile_sha256

    blocking = process_checker()
    if blocking:
        raise PackInstallError(f"检测到运行中的进程，拒绝切换插件：{', '.join(blocking)}")

    game_dir = environment.path("game_dir")
    backup_root = environment.path("runtime_dir") / "install-backups"
    disabled_root = environment.path("runtime_dir") / "disabled-packs" / pack_id
    operations: list[tuple[str, Path, Path, str, Path | None]] = []

    for item in pack["files"]:
        relative_path = item["path"]
        if not _is_safe_relative_path(relative_path):
            raise PackInstallError(f"插件文件路径不安全：{relative_path}")
        destination = game_dir / relative_path
        hidden = disabled_root / relative_path
        action = item["action"]
        if enabled:
            if not hidden.is_file():
                raise PackInstallError(f"停用区缺少插件文件：{hidden}")
            if action == "created" and destination.exists():
                if not destination.is_file():
                    raise PackInstallError(f"目标位置已被其他文件占用：{destination}")
                legacy_backup = (
                    backup_root
                    / f"legacy-disabled-{pack_id}-{uuid.uuid4().hex[:8]}"
                    / relative_path
                )
                operations.append(
                    ("restore_overwrite", destination, hidden, action, legacy_backup)
                )
            else:
                operations.append(("restore", destination, hidden, action, None))
        else:
            if not destination.is_file():
                raise PackInstallError(f"插件文件不存在，无法停用：{destination}")
            if hidden.exists():
                raise PackInstallError(f"停用区已有同名文件：{hidden}")
            backup_path: Path | None = None
            if action == "replaced":
                raw_backup = item.get("backup")
                if not isinstance(raw_backup, str) or not _is_safe_relative_path(
                    raw_backup.replace("\\", "/")
                ):
                    raise PackInstallError(f"缺少可用的原始备份记录：{relative_path}")
                backup_path = backup_root / raw_backup
                if not backup_path.is_file():
                    raise PackInstallError(f"原始备份不存在，无法安全停用：{backup_path}")
            operations.append(("hide", destination, hidden, action, backup_path))

    undo: list[tuple[str, Path, Path, str, Path | None]] = []
    try:
        for kind, destination, hidden, action, backup_path in operations:
            hidden.parent.mkdir(parents=True, exist_ok=True)
            if kind == "restore":
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.replace(hidden, destination)
                cache = artifact_cache_for(environment)
                cache.invalidate(destination)
                cache.invalidate(hidden)
                undo.append((kind, destination, hidden, action, backup_path))
            elif kind == "restore_overwrite":
                if backup_path is None:
                    raise PackInstallError("旧版停用文件缺少兼容备份路径")
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(destination, backup_path)
                if file_sha256(destination) != file_sha256(backup_path):
                    raise PackInstallError("旧版停用文件兼容备份校验失败")
                os.replace(hidden, destination)
                cache = artifact_cache_for(environment)
                cache.invalidate(destination)
                cache.invalidate(hidden)
                undo.append((kind, destination, hidden, action, backup_path))
            else:
                os.replace(destination, hidden)
                cache = artifact_cache_for(environment)
                cache.invalidate(destination)
                cache.invalidate(hidden)
                try:
                    if backup_path is not None:
                        shutil.copy2(backup_path, destination)
                        cache.invalidate(destination)
                except Exception:
                    os.replace(hidden, destination)
                    cache.invalidate(destination)
                    cache.invalidate(hidden)
                    raise
                undo.append((kind, destination, hidden, action, backup_path))

        pack["enabled"] = enabled
        profile_path, profile_sha256, _activation = _write_profile_outputs(
            environment,
            ledger,
        )
        ledger["generated_profile"] = {
            "file_name": profile_path.name,
            "sha256": profile_sha256,
        }
        errors = validate_data(ledger, ProtocolKind.INSTALL_LEDGER)
        if errors:
            raise PackInstallError("切换启用状态后的安装账本无效：" + "；".join(errors))
        _write_ledger_atomic(ledger_path, ledger)
    except Exception:
        for kind, destination, hidden, _action, backup_path in reversed(undo):
            if kind in {"restore", "restore_overwrite"}:
                if destination.exists():
                    os.replace(destination, hidden)
                    artifact_cache_for(environment).invalidate(destination)
                    artifact_cache_for(environment).invalidate(hidden)
                if (
                    kind == "restore_overwrite"
                    and backup_path is not None
                    and backup_path.is_file()
                ):
                    shutil.copy2(backup_path, destination)
                    artifact_cache_for(environment).invalidate(destination)
            else:
                destination.unlink(missing_ok=True)
                if hidden.exists():
                    os.replace(hidden, destination)
                    artifact_cache_for(environment).invalidate(destination)
                    artifact_cache_for(environment).invalidate(hidden)
        raise

    artifact_cache_for(environment).flush()
    return ledger, profile_path, profile_sha256


def _remove_quarantined_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path)


def _dependent_pack_ids(
    environment: EnvironmentSnapshot,
    ledger: dict[str, Any],
    pack_id: str,
) -> tuple[str, ...]:
    from er_mod_manager.services.plugins import build_plugin_registry

    registry = build_plugin_registry(environment, ledger)
    target = registry.by_pack_id(pack_id)
    if (
        target is None
        or target.activation_kind != "core"
        or not target.activation_id
    ):
        return ()
    return tuple(
        sorted(
            plugin.pack_id
            for plugin in registry.plugins
            if plugin.pack_id != pack_id
            and plugin.activation_kind == "module"
            and plugin.requires_core == target.activation_id
        )
    )


def delete_disabled_pack(
    environment: EnvironmentSnapshot,
    pack_id: str,
    *,
    process_checker: Callable[[], tuple[str, ...]] = running_game_processes,
) -> PackDeletionResult:
    """Permanently remove disabled pack files and modeled profile state.

    Install backups and input archives are deliberately preserved as recovery
    evidence and are never part of the deletion target set.
    """

    ledger_path = _ledger_path(environment)
    ledger = _load_existing_ledger(ledger_path)
    if not ledger:
        raise PackInstallError(f"安装账本不存在：{ledger_path}")

    pack = next((item for item in ledger["packs"] if item["id"] == pack_id), None)
    if pack is None:
        raise PackInstallError(f"安装账本中没有插件：{pack_id}")
    if pack.get("enabled", True) is not False:
        raise PackInstallError(f"启用中的插件不能删除，请先停用：{pack_id}")
    if pack.get("locked") is True or pack_id in LOCKED_PACK_IDS:
        raise PackInstallError(f"插件为固定启用项，不能删除：{pack_id}")
    dependents = _dependent_pack_ids(environment, ledger, pack_id)
    if dependents:
        raise PackDependencyError(
            f"仍有其他插件依赖该核心，不能删除：{pack_id}（{', '.join(dependents)}）"
        )

    blocking = process_checker()
    if blocking:
        raise PackInstallError(
            f"检测到运行中的进程，拒绝删除插件：{', '.join(blocking)}"
        )

    runtime_dir = environment.path("runtime_dir").resolve()
    hidden_root = (runtime_dir / "disabled-packs" / pack_id).resolve()
    if hidden_root.parent != (runtime_dir / "disabled-packs").resolve():
        raise PackInstallError(f"停用区路径不安全：{hidden_root}")
    if not hidden_root.is_dir():
        raise PackInstallError(f"停用区目录不存在，无法完整删除：{hidden_root}")

    for item in pack["files"]:
        relative_path = item["path"]
        if not _is_safe_relative_path(relative_path):
            raise PackInstallError(f"插件文件路径不安全：{relative_path}")
        hidden = hidden_root / relative_path
        if not hidden.is_file():
            raise PackInstallError(f"停用区文件缺失，无法完整删除：{hidden}")

    new_ledger = json.loads(json.dumps(ledger))
    new_ledger["packs"] = [
        item for item in new_ledger["packs"] if item["id"] != pack_id
    ]
    token = uuid.uuid4().hex[:10]
    quarantined: list[tuple[Path, Path]] = []
    warnings: list[str] = []
    rollback_failure: str | None = None
    cache = artifact_cache_for(environment)

    try:
        temporary = hidden_root.with_name(
            f".{hidden_root.name}.er-mm-delete-{token}"
        )
        if temporary.exists():
            raise PackInstallError(f"删除暂存路径已存在：{temporary}")
        os.replace(hidden_root, temporary)
        quarantined.append((hidden_root, temporary))
        cache.invalidate(hidden_root)

        profile_path, profile_sha256, _activation = _write_profile_outputs(
            environment,
            new_ledger,
        )
        new_ledger["generated_profile"] = {
            "file_name": profile_path.name,
            "sha256": profile_sha256,
        }
        errors = validate_data(new_ledger, ProtocolKind.INSTALL_LEDGER)
        if errors:
            raise PackInstallError(
                "删除插件后的安装账本无效：" + "；".join(errors)
            )
        _write_ledger_atomic(ledger_path, new_ledger)
    except Exception as exc:
        for original, temporary in reversed(quarantined):
            if temporary.exists() and not original.exists():
                os.replace(temporary, original)
                cache.invalidate(original)
        try:
            _write_profile_outputs(environment, ledger)
            _write_ledger_atomic(ledger_path, ledger)
        except (OSError, ValueError, PackInstallError) as rollback_exc:
            rollback_failure = str(rollback_exc)
        cache.clear()
        cache.flush()
        if rollback_failure is not None:
            raise PackInstallError(
                f"{exc}；回滚元数据失败：{rollback_failure}"
            ) from exc
        if isinstance(exc, PackInstallError):
            raise
        raise PackInstallError(f"删除停用插件失败：{exc}") from exc

    for original, temporary in quarantined:
        try:
            _remove_quarantined_path(temporary)
        except OSError as exc:
            warnings.append(f"删除暂存清理失败：{temporary}（{exc}）")

    cache.clear()
    cache.flush()
    return PackDeletionResult(
        pack_id=pack_id,
        name=str(pack["name"]),
        removed_paths=tuple(original for original, _temporary in quarantined),
        ledger_path=ledger_path,
        generated_profile_path=profile_path,
        generated_profile_sha256=profile_sha256,
        warnings=tuple(warnings),
    )


def install_pack(
    environment: EnvironmentSnapshot,
    source: Path,
    *,
    pack_id: str,
    name: str,
    version: str,
    native_paths: list[str] | None = None,
    native_optional: bool = True,
    delay_ms: int | None = None,
    load_early: bool = False,
    initializer_function: str | None = None,
    base_profile: str = "convergence.me3",
    extra_roots: list[str] | None = None,
    root_mappings: list[str] | None = None,
    package_specs: list[str] | None = None,
    switch_base_profile: bool = False,
    replace: bool = False,
    process_checker: Callable[[], tuple[str, ...]] = running_game_processes,
) -> InstallResult:
    plan = build_install_plan(
        environment,
        source,
        pack_id=pack_id,
        name=name,
        version=version,
        native_paths=native_paths,
        native_optional=native_optional,
        delay_ms=delay_ms,
        load_early=load_early,
        initializer_function=initializer_function,
        base_profile=base_profile,
        extra_roots=extra_roots,
        root_mappings=root_mappings,
        package_specs=package_specs,
        switch_base_profile=switch_base_profile,
        replace=replace,
    )

    blocking = process_checker()
    if blocking:
        raise PackInstallError(f"检测到运行中的进程，拒绝安装：{', '.join(blocking)}")

    existing = _load_existing_ledger(plan.ledger_path)
    if existing:
        ledger = json.loads(json.dumps(existing))
    else:
        ledger = {
            "schema_version": 1,
            "base_profile": base_profile,
            "generated_profile": {
                "file_name": plan.generated_profile_path.name,
                "sha256": "0" * 64,
            },
            "packs": [],
        }
    ledger["base_profile"] = base_profile
    previous_pack = (
        next((item for item in ledger["packs"] if item["id"] == pack_id), None)
        if replace
        else None
    )

    installed_at = _utc_now()
    backup_run_id = (
        installed_at.replace("-", "").replace(":", "")
        + f"-{pack_id}-{uuid.uuid4().hex[:8]}"
    )
    pack_record: dict[str, Any] = {
        "id": pack_id,
        "name": name,
        "version": version,
        "installed_at": installed_at,
        "enabled": plan.enabled,
        "source": {
            "file_name": plan.source.name,
            "sha256": plan.source_sha256,
        },
        "files": [
            {
                "path": item.relative_path,
                "size": item.size,
                "sha256": item.sha256,
                "action": item.action,
                **(
                    {"backup": item.inherited_backup or f"{backup_run_id}/{item.relative_path}"}
                    if item.action == "replaced"
                    else {}
                ),
            }
            for item in plan.files
        ],
        "natives": [
            {
                "path": native.path,
                "optional": native.optional,
                **({"delay_ms": native.delay_ms} if native.delay_ms is not None else {}),
                **({"load_early": True} if native.load_early else {}),
                **(
                    {"initializer_function": native.initializer_function}
                    if native.initializer_function is not None
                    else {}
                ),
            }
            for native in plan.natives
        ],
        "packages": [
            {
                "id": package.id,
                "path": package.path,
            }
            for package in plan.packages
        ],
    }
    if previous_pack is not None and previous_pack.get("locked") is True:
        pack_record["locked"] = True
    if replace:
        replace_index = next(
            (index for index, pack in enumerate(ledger["packs"]) if pack["id"] == pack_id),
            None,
        )
        if replace_index is None:
            raise PackInstallError(f"安装账本中没有可替换的 pack id：{pack_id}")
        ledger["packs"][replace_index] = pack_record
    else:
        ledger["packs"].append(pack_record)
    provisional_errors = validate_data(ledger, ProtocolKind.INSTALL_LEDGER)
    if provisional_errors:
        raise PackInstallError("生成安装账本失败：" + "；".join(provisional_errors))

    ledger_by_path = {item["path"]: item for item in pack_record["files"]}
    committed: list[tuple[Path, Path | None]] = []
    backup_run_dir = plan.backup_root / backup_run_id
    used_backup = False

    try:
        for removal in plan.removals:
            removal_source = removal.source
            if not removal_source.is_file():
                raise PackInstallError(
                    f"旧版文件不存在，无法在替换时清理：{removal.relative_path}"
                )
            backup_path = backup_run_dir / removal.relative_path
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(removal_source, backup_path)
            if file_sha256(backup_path) != file_sha256(removal_source):
                raise PackInstallError(f"旧版文件备份校验失败：{removal.relative_path}")
            used_backup = True
            if plan.enabled and removal.action == "replaced":
                if removal.original_backup is None or not removal.original_backup.is_file():
                    raise PackInstallError(
                        f"缺少可用于恢复的原始备份：{removal.relative_path}"
                    )
                temp_restore = removal_source.with_name(
                    f".{removal_source.name}.er-mm-{uuid.uuid4().hex}.tmp"
                )
                try:
                    shutil.copy2(removal.original_backup, temp_restore)
                    os.replace(temp_restore, removal_source)
                    artifact_cache_for(environment).invalidate(removal_source)
                finally:
                    temp_restore.unlink(missing_ok=True)
                committed.append((removal_source, backup_path))
            else:
                removal_source.unlink()
                artifact_cache_for(environment).invalidate(removal_source)
                committed.append((removal_source, backup_path))

        with zipfile.ZipFile(plan.source) as archive:
            for planned in plan.files:
                destination = planned.destination
                destination.parent.mkdir(parents=True, exist_ok=True)
                temp_path = destination.with_name(
                    f".{destination.name}.er-mm-{uuid.uuid4().hex}.tmp"
                )
                backup_path: Path | None = None
                try:
                    with archive.open(planned.member_name) as source_stream:
                        digest = hashlib.sha256()
                        size = 0
                        with temp_path.open("wb") as output_stream:
                            for chunk in iter(lambda: source_stream.read(1024 * 1024), b""):
                                output_stream.write(chunk)
                                digest.update(chunk)
                                size += len(chunk)
                    if size != planned.size or digest.hexdigest() != planned.sha256:
                        raise PackInstallError(f"暂存文件校验失败：{planned.relative_path}")

                    if destination.exists():
                        existing_hash = file_sha256(destination)
                        backup_path = backup_run_dir / planned.relative_path
                        backup_path.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(destination, backup_path)
                        if file_sha256(backup_path) != existing_hash:
                            raise PackInstallError(f"备份校验失败：{planned.relative_path}")
                        if planned.action == "replaced" and planned.inherited_backup is None:
                            ledger_by_path[planned.relative_path]["backup"] = (
                                f"{backup_run_id}/{planned.relative_path}"
                            )
                        used_backup = True

                    os.replace(temp_path, destination)
                    artifact_cache_for(environment).invalidate(destination)
                    committed.append((destination, backup_path))
                finally:
                    temp_path.unlink(missing_ok=True)

        profile_path, profile_sha256, _activation = _write_profile_outputs(
            environment,
            {**ledger, "base_profile": base_profile},
        )
        ledger["generated_profile"] = {
            "file_name": profile_path.name,
            "sha256": profile_sha256,
        }
        final_errors = validate_data(ledger, ProtocolKind.INSTALL_LEDGER)
        if final_errors:
            raise PackInstallError("最终安装账本无效：" + "；".join(final_errors))

        _write_ledger_atomic(plan.ledger_path, ledger)
    except Exception:
        _rollback_committed(committed)
        artifact_cache_for(environment).clear()
        artifact_cache_for(environment).flush()
        raise

    artifact_cache_for(environment).flush()
    return InstallResult(
        plan=plan,
        ledger_path=plan.ledger_path,
        generated_profile_path=plan.generated_profile_path,
        generated_profile_sha256=profile_sha256,
        backup_run_dir=backup_run_dir if used_backup else None,
    )


def _write_profile_outputs(
    environment: EnvironmentSnapshot,
    ledger: dict[str, Any],
) -> tuple[Path, str, ActivationWriteResult]:
    registry = build_plugin_registry(environment, ledger)
    profile_path, profile_sha256 = write_managed_profile(
        environment,
        ledger["base_profile"],
        ledger["packs"],
        effective_pack_ids={
            plugin.pack_id for plugin in registry.plugins if plugin.effective_enabled
        },
        pack_order=[plugin.pack_id for plugin in registry.plugins],
    )
    try:
        activation = write_activation_snapshot(
            environment,
            ledger,
            profile_path=profile_path,
            profile_sha256=profile_sha256,
            registry=registry,
        )
    except ValueError as exc:
        raise PackInstallError(str(exc)) from exc
    return profile_path, profile_sha256, activation
