from __future__ import annotations

import hashlib
import json
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.experience_migration import (
    ExperienceMigrationError,
    migrate_experience,
)
from er_mod_manager.services.installer import (
    PackInstallError,
    load_pack_ledger,
    running_game_processes,
)

MANIFEST_FILE = "release-manifest.json"
PACKAGE_INDEX_FILE = "package-index.json"
RELEASE_VERSION_PATTERN = re.compile(
    r"^\d+\.\d+\.\d+"
    r"(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)


class ReleaseBundleError(ValueError):
    """Raised when a release bundle is unsafe, inconsistent, or inapplicable."""


@dataclass(frozen=True)
class ReleaseBundleInspection:
    path: Path
    archive_sha256: str
    manifest: dict[str, Any]
    package_index: dict[str, Any]


@dataclass(frozen=True)
class ReleaseInstallResult:
    inspection: ReleaseBundleInspection
    applied: bool
    migration: dict[str, Any]
    report_path: Path | None
    snapshot_dir: Path | None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_member_name(name: str) -> bool:
    normalized = name.replace("\\", "/")
    path = Path(normalized)
    return (
        normalized == name
        and not normalized.startswith("/")
        and ":" not in normalized
        and ".." not in path.parts
        and normalized not in {"", "."}
    )


def _load_json_member(archive: zipfile.ZipFile, name: str) -> dict[str, Any]:
    try:
        document = json.loads(archive.read(name).decode("utf-8-sig"))
    except KeyError as exc:
        raise ReleaseBundleError(f"发布包缺少 {name}") from exc
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ReleaseBundleError(f"{name} 不是有效的 UTF-8 JSON：{exc}") from exc
    if not isinstance(document, dict):
        raise ReleaseBundleError(f"{name} 根节点必须是 JSON 对象")
    return document


def _require_text(document: dict[str, Any], key: str) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not value:
        raise ReleaseBundleError(f"发布清单字段 {key} 必须是非空字符串")
    return value


def _require_semver(document: dict[str, Any], key: str) -> str:
    value = _require_text(document, key)
    if RELEASE_VERSION_PATTERN.fullmatch(value) is None:
        raise ReleaseBundleError(f"发布清单字段 {key} 不是 SemVer：{value}")
    return value


def _validate_package_records(
    records: object,
    *,
    label: str,
) -> list[dict[str, Any]]:
    if not isinstance(records, list):
        raise ReleaseBundleError(f"{label} 必须是数组")
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ReleaseBundleError(f"{label}[{index}] 必须是对象")
        pack_id = _require_text(record, "id")
        if pack_id in seen:
            raise ReleaseBundleError(f"{label} 存在重复 pack id：{pack_id}")
        seen.add(pack_id)
        _require_text(record, "version")
        file_name = _require_text(record, "file")
        if not _safe_member_name(file_name) or "/" in file_name:
            raise ReleaseBundleError(f"{label} 文件必须位于发布包根目录：{file_name}")
        digest = _require_text(record, "sha256")
        if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise ReleaseBundleError(f"{label} 的 SHA-256 无效：{pack_id}")
        normalized.append(record)
    return normalized


def inspect_release_bundle(bundle_path: Path) -> ReleaseBundleInspection:
    path = Path(bundle_path).resolve()
    if not path.is_file():
        raise ReleaseBundleError(f"发布包不存在：{path}")
    try:
        with zipfile.ZipFile(path) as archive:
            names = [info.filename for info in archive.infolist() if not info.is_dir()]
            if len(names) != len(set(names)):
                raise ReleaseBundleError("发布包包含重复成员")
            unsafe = next((name for name in names if not _safe_member_name(name)), None)
            if unsafe is not None:
                raise ReleaseBundleError(f"发布包成员路径不安全：{unsafe}")
            if any("/" in name for name in names):
                raise ReleaseBundleError("发布包根目录不得包含子目录成员")

            manifest = _load_json_member(archive, MANIFEST_FILE)
            if manifest.get("schema_version") != 1:
                raise ReleaseBundleError("仅支持 schema_version = 1 的发布清单")
            _require_semver(manifest, "bundle_version")
            channel = _require_text(manifest, "channel")
            if channel not in {"public", "internal"}:
                raise ReleaseBundleError(f"未知发布渠道：{channel}")
            kind = _require_text(manifest, "kind")
            if kind not in {"bundle", "update"}:
                raise ReleaseBundleError(f"未知发布类型：{kind}")

            index_record = manifest.get("package_index")
            if not isinstance(index_record, dict):
                raise ReleaseBundleError("package_index 必须是对象")
            index_name = _require_text(index_record, "file")
            if not _safe_member_name(index_name) or "/" in index_name:
                raise ReleaseBundleError("package_index.file 必须位于发布包根目录")
            expected_index_hash = _require_text(index_record, "sha256")
            actual_index_hash = hashlib.sha256(archive.read(index_name)).hexdigest()
            if actual_index_hash != expected_index_hash:
                raise ReleaseBundleError("package-index.json 哈希与发布清单不一致")
            package_index = _load_json_member(archive, index_name)
            if package_index.get("release") != manifest["bundle_version"]:
                raise ReleaseBundleError("package-index.release 与 bundle_version 不一致")

            manifest_packages = _validate_package_records(
                manifest.get("packages"),
                label="manifest.packages",
            )
            index_packages = _validate_package_records(
                package_index.get("packages"),
                label="package-index.packages",
            )
            manifest_by_id = {record["id"]: record for record in manifest_packages}
            index_by_id = {record["id"]: record for record in index_packages}
            if set(manifest_by_id) != set(index_by_id):
                raise ReleaseBundleError("发布清单与 package-index 的包集合不一致")
            for pack_id, expected in manifest_by_id.items():
                actual = index_by_id[pack_id]
                for key in ("version", "file", "sha256"):
                    if actual.get(key) != expected.get(key):
                        raise ReleaseBundleError(
                            f"发布清单与 package-index 的 {pack_id}.{key} 不一致"
                        )

            archive_hashes = {
                name: hashlib.sha256(archive.read(name)).hexdigest() for name in names
            }
            expected_files = {
                MANIFEST_FILE,
                index_name,
                *(record["file"] for record in manifest_packages),
            }
            if set(names) != expected_files:
                extra = sorted(set(names) - expected_files)
                missing = sorted(expected_files - set(names))
                raise ReleaseBundleError(
                    f"发布包成员与清单不一致；缺少 {missing}，多余 {extra}"
                )
            for record in manifest_packages:
                if archive_hashes[record["file"]] != record["sha256"]:
                    raise ReleaseBundleError(f"包文件哈希不一致：{record['file']}")

            excluded = manifest.get("excluded_packages", [])
            if not isinstance(excluded, list):
                raise ReleaseBundleError("excluded_packages 必须是数组")
            excluded_ids = {
                _require_text(item, "id")
                for item in excluded
                if isinstance(item, dict)
            }
            if len(excluded_ids) != len(excluded):
                raise ReleaseBundleError("excluded_packages 每项都必须是带 id 的对象")
            if excluded_ids & set(index_by_id):
                raise ReleaseBundleError("被排除组件不得同时出现在发布包中")

            baseline_packages = _validate_package_records(
                manifest.get("baseline_packages", []),
                label="manifest.baseline_packages",
            )
            if kind == "update":
                _require_semver(manifest, "baseline_version")
                if not baseline_packages:
                    raise ReleaseBundleError("升级包必须声明 baseline_packages")
            elif manifest.get("baseline_version") is not None or baseline_packages:
                raise ReleaseBundleError("完整包不得声明升级基线")
    except zipfile.BadZipFile as exc:
        raise ReleaseBundleError(f"发布包不是有效 ZIP：{path}") from exc

    return ReleaseBundleInspection(
        path=path,
        archive_sha256=sha256_file(path),
        manifest=manifest,
        package_index=package_index,
    )


def _validate_installed_baseline(
    environment: EnvironmentSnapshot,
    inspection: ReleaseBundleInspection,
) -> None:
    manifest = inspection.manifest
    ledger = load_pack_ledger(environment)
    installed = {
        pack["id"]: pack
        for pack in (ledger or {}).get("packs", [])
        if isinstance(pack, dict) and isinstance(pack.get("id"), str)
    }

    if manifest["channel"] == "public":
        excluded = {
            item["id"]
            for item in manifest.get("excluded_packages", [])
            if isinstance(item, dict)
        }
        present = sorted(excluded & set(installed))
        if present:
            raise ReleaseBundleError(
                "公开渠道拒绝覆盖包含内部/受限组件的根目录：" + ", ".join(present)
            )

    if manifest["kind"] == "update":
        target_packages = manifest.get("packages", [])
        already_at_target = bool(target_packages)
        for expected in target_packages:
            actual = installed.get(expected["id"])
            source = actual.get("source") if isinstance(actual, dict) else None
            if (
                not isinstance(actual, dict)
                or not isinstance(source, dict)
                or actual.get("version") != expected["version"]
                or source.get("sha256") != expected["sha256"]
            ):
                already_at_target = False
                break
        if already_at_target:
            return

        for expected in manifest.get("baseline_packages", []):
            actual = installed.get(expected["id"])
            if actual is None:
                raise ReleaseBundleError(f"升级基线缺少已安装组件：{expected['id']}")
            source = actual.get("source")
            if not isinstance(source, dict):
                raise ReleaseBundleError(f"已安装组件缺少来源哈希：{expected['id']}")
            if actual.get("version") != expected["version"]:
                raise ReleaseBundleError(
                    f"升级基线版本不一致：{expected['id']} "
                    f"{actual.get('version')} != {expected['version']}"
                )
            if source.get("sha256") != expected["sha256"]:
                raise ReleaseBundleError(f"升级基线包哈希不一致：{expected['id']}")


def _extract_bundle(inspection: ReleaseBundleInspection, destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(inspection.path) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            target = destination / info.filename
            if target.parent != destination:
                raise ReleaseBundleError(f"拒绝解压非根成员：{info.filename}")
            target.write_bytes(archive.read(info))
    return destination


def _initial_bundle_ledger(environment: EnvironmentSnapshot) -> dict[str, Any]:
    profiles_dir = environment.path("me3_profiles_dir")
    profiles = sorted(
        path.name for path in profiles_dir.glob("*.me3") if path.is_file()
    )
    if "convergence.me3" in profiles:
        base_profile = "convergence.me3"
    elif len(profiles) == 1:
        base_profile = profiles[0]
    else:
        raise ReleaseBundleError(
            "完整包安装需要 convergence.me3 或唯一的基准 profile"
        )
    return {
        "schema_version": 1,
        "base_profile": base_profile,
        "generated_profile": {
            "file_name": f"{Path(base_profile).stem}-managed.me3",
            "sha256": "0" * 64,
        },
        "packs": [],
    }


def install_release_bundle(
    environment: EnvironmentSnapshot,
    bundle_path: Path,
    *,
    apply: bool = False,
    process_checker=running_game_processes,
) -> ReleaseInstallResult:
    inspection = inspect_release_bundle(bundle_path)
    _validate_installed_baseline(environment, inspection)
    manifest = inspection.manifest
    requested_packs = tuple(str(item["id"]) for item in manifest["packages"])
    initial_ledger = None
    if manifest["kind"] == "bundle" and load_pack_ledger(environment) is None:
        initial_ledger = _initial_bundle_ledger(environment)

    if apply:
        staging_dir = (
            environment.path("runtime_dir")
            / "release-bundles"
            / inspection.archive_sha256
        )
        _extract_bundle(inspection, staging_dir)
        try:
            result = migrate_experience(
                environment,
                staging_dir / PACKAGE_INDEX_FILE,
                packs=requested_packs,
                initial_ledger=initial_ledger,
                allow_new_packages=True,
                apply=True,
                process_checker=process_checker,
            )
        except (ExperienceMigrationError, PackInstallError) as exc:
            raise ReleaseBundleError(str(exc)) from exc
        return ReleaseInstallResult(
            inspection=inspection,
            applied=result.applied,
            migration=result.report,
            report_path=result.report_path,
            snapshot_dir=result.snapshot_dir,
        )

    with tempfile.TemporaryDirectory(prefix="er-mm-release-preview-") as temporary:
        staging_dir = _extract_bundle(inspection, Path(temporary))
        try:
            result = migrate_experience(
                environment,
                staging_dir / PACKAGE_INDEX_FILE,
                packs=requested_packs,
                initial_ledger=initial_ledger,
                allow_new_packages=True,
                apply=False,
                process_checker=process_checker,
            )
        except (ExperienceMigrationError, PackInstallError) as exc:
            raise ReleaseBundleError(str(exc)) from exc
    return ReleaseInstallResult(
        inspection=inspection,
        applied=False,
        migration=result.report,
        report_path=None,
        snapshot_dir=None,
    )


def verification_report(inspection: ReleaseBundleInspection) -> dict[str, Any]:
    manifest = inspection.manifest
    return {
        "status": "ok",
        "archive": str(inspection.path),
        "archive_sha256": inspection.archive_sha256,
        "schema_version": manifest["schema_version"],
        "channel": manifest["channel"],
        "kind": manifest["kind"],
        "bundle_version": manifest["bundle_version"],
        "baseline_version": manifest.get("baseline_version"),
        "package_count": len(manifest["packages"]),
        "package_ids": [record["id"] for record in manifest["packages"]],
        "excluded_package_ids": [
            record["id"] for record in manifest.get("excluded_packages", [])
        ],
    }
