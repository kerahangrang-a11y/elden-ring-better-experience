from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from er_mod_manager.protocols import ProtocolKind, validate_data
from er_mod_manager.services.activations import (
    RUNTIME_ACTIVATION_PATH,
    activation_snapshot_document,
)
from er_mod_manager.services.baseline_inventory import (
    BaselineError,
    BaselineManifest,
    ensure_baseline_manifest,
)
from er_mod_manager.services.cache import artifact_cache_for
from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.installer import PackInstallError, load_pack_ledger
from er_mod_manager.services.launch_entries import scan_launch_entries
from er_mod_manager.services.managed_storage import (
    StorageInventory,
    scan_managed_storage,
)
from er_mod_manager.services.plugins import (
    PluginDescriptor,
    PluginRegistry,
    build_plugin_registry,
)
from er_mod_manager.services.profile_builder import (
    ProfileBuildError,
    render_managed_profile,
)

AuditSeverity = Literal["error", "warning", "info"]
AuditConclusion = Literal["PASS", "WARN", "BLOCKED"]
_RUNTIME_ARTIFACT_SUFFIXES = frozenset({".dmp", ".log", ".tmp"})
_CONFIG_SUFFIXES = frozenset({".cfg", ".conf", ".ini"})


class ManagementAuditError(ValueError):
    """Raised when the manager state cannot be audited at all."""


@dataclass(frozen=True)
class AuditFinding:
    code: str
    severity: AuditSeverity
    message: str
    pack_id: str | None = None
    path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
        }
        if self.pack_id is not None:
            payload["pack_id"] = self.pack_id
        if self.path is not None:
            payload["path"] = self.path
        return payload


@dataclass
class PackAudit:
    pack_id: str
    name: str
    version: str
    enabled: bool
    protocol: Literal["v2", "legacy", "invalid"]
    config_kind: str
    config_count: int
    file_count: int
    present_count: int = 0
    matched_count: int = 0
    profile_referenced: bool = False
    activation_effective: bool | None = None
    source_archived: bool = False
    backup_complete: bool = True
    conclusion: AuditConclusion = "PASS"
    findings: list[AuditFinding] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "pack_id": self.pack_id,
            "name": self.name,
            "version": self.version,
            "enabled": self.enabled,
            "protocol": self.protocol,
            "config_kind": self.config_kind,
            "config_count": self.config_count,
            "file_count": self.file_count,
            "present_count": self.present_count,
            "matched_count": self.matched_count,
            "profile_referenced": self.profile_referenced,
            "activation_effective": self.activation_effective,
            "source_archived": self.source_archived,
            "backup_complete": self.backup_complete,
            "conclusion": self.conclusion,
            "findings": [finding.to_dict() for finding in self.findings],
        }


@dataclass(frozen=True)
class InventoryAudit:
    managed_file_count: int
    managed_present_count: int
    managed_hash_match_count: int
    baseline_file_count: int
    baseline_preserved_count: int
    baseline_diverged_count: int
    manager_generated_count: int
    launch_config_count: int
    runtime_artifact_count: int
    unmanaged_count: int
    stale_disabled_count: int
    baseline_diverged_paths: tuple[str, ...] = ()
    unmanaged_paths: tuple[str, ...] = ()
    stale_disabled_paths: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "managed_file_count": self.managed_file_count,
            "managed_present_count": self.managed_present_count,
            "managed_hash_match_count": self.managed_hash_match_count,
            "baseline_file_count": self.baseline_file_count,
            "baseline_preserved_count": self.baseline_preserved_count,
            "baseline_diverged_count": self.baseline_diverged_count,
            "manager_generated_count": self.manager_generated_count,
            "launch_config_count": self.launch_config_count,
            "runtime_artifact_count": self.runtime_artifact_count,
            "unmanaged_count": self.unmanaged_count,
            "stale_disabled_count": self.stale_disabled_count,
            "baseline_diverged_paths": list(self.baseline_diverged_paths),
            "unmanaged_paths": list(self.unmanaged_paths),
            "stale_disabled_paths": list(self.stale_disabled_paths),
        }


@dataclass(frozen=True)
class ManagementAuditReport:
    generated_at: str
    config_path: str
    workspace_dir: str
    game_dir: str
    baseline: BaselineManifest
    packs: tuple[PackAudit, ...]
    inventory: InventoryAudit
    profile_ok: bool
    activation_ok: bool
    storage: dict[str, Any]
    launch_entries: tuple[dict[str, Any], ...]
    findings: tuple[AuditFinding, ...]
    conclusion: AuditConclusion

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "generated_at": self.generated_at,
            "config_path": self.config_path,
            "workspace_dir": self.workspace_dir,
            "game_dir": self.game_dir,
            "baseline": {
                "manifest": self.baseline.path.as_posix(),
                "generated_at": self.baseline.generated_at,
                "source_count": len(self.baseline.sources),
                "file_count": len(self.baseline.files),
                "sources": [source.to_dict() for source in self.baseline.sources],
            },
            "summary": {
                "pack_count": len(self.packs),
                "enabled_count": sum(1 for pack in self.packs if pack.enabled),
                "disabled_count": sum(1 for pack in self.packs if not pack.enabled),
                "v2_count": sum(1 for pack in self.packs if pack.protocol == "v2"),
                "legacy_count": sum(
                    1 for pack in self.packs if pack.protocol == "legacy"
                ),
                "invalid_count": sum(
                    1 for pack in self.packs if pack.protocol == "invalid"
                ),
                "pass_count": sum(
                    1 for pack in self.packs if pack.conclusion == "PASS"
                ),
                "warn_count": sum(
                    1 for pack in self.packs if pack.conclusion == "WARN"
                ),
                "blocked_count": sum(
                    1 for pack in self.packs if pack.conclusion == "BLOCKED"
                ),
                "profile_ok": self.profile_ok,
                "activation_ok": self.activation_ok,
                "conclusion": self.conclusion,
            },
            "inventory": self.inventory.to_dict(),
            "storage": self.storage,
            "launch_entries": list(self.launch_entries),
            "packs": [pack.to_dict() for pack in self.packs],
            "findings": [finding.to_dict() for finding in self.findings],
        }


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _normalized_relative(raw_path: str) -> str:
    value = raw_path.replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return value


def _path_key(path: Path) -> str:
    return path.resolve().as_posix().casefold()


def _is_runtime_artifact(relative_path: str) -> bool:
    normalized = relative_path.replace("\\", "/")
    folded = normalized.casefold()
    name = Path(normalized).name.casefold()
    if Path(name).suffix in _RUNTIME_ARTIFACT_SUFFIXES:
        return True
    if name.endswith(".state.ini"):
        return True
    if folded.startswith("seamlesscoop/crashdumps/"):
        return True
    return folded.startswith("eldenringdlss/") and (
        name == "reshade2.ini" or name.startswith("reshadepreset")
    )


def _iter_files(root: Path):
    if not root.is_dir():
        return
    for path in root.rglob("*"):
        try:
            if path.is_file():
                yield path
        except OSError:
            continue


def _pack_config(pack: dict[str, Any], descriptor: PluginDescriptor) -> tuple[str, int]:
    if descriptor.status == "plugin":
        return f"v2-schema:{len(descriptor.config_files)}", len(descriptor.config_files)
    candidates: list[str] = []
    for item in pack.get("files", []):
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            continue
        relative = _normalized_relative(item["path"])
        name = Path(relative).name.casefold()
        suffix = Path(relative).suffix.casefold()
        if (
            suffix in _CONFIG_SUFFIXES
            or (suffix == ".toml" and ("config" in name or "setting" in name))
        ):
            candidates.append(relative)
    if candidates:
        return "legacy-unbound", len(candidates)
    return "none", 0


def _conclusion(findings: list[AuditFinding]) -> AuditConclusion:
    if any(item.severity == "error" for item in findings):
        return "BLOCKED"
    if any(item.severity == "warning" for item in findings):
        return "WARN"
    return "PASS"


def _add_pack_finding(
    packs: dict[str, PackAudit],
    finding: AuditFinding,
) -> None:
    if finding.pack_id is None:
        return
    pack = packs.get(finding.pack_id)
    if pack is not None:
        pack.findings.append(finding)


def _scan_runtime_and_game_files(
    *,
    environment: EnvironmentSnapshot,
    ledger: dict[str, Any],
    baseline: BaselineManifest,
    descriptors: dict[str, PluginDescriptor],
) -> tuple[InventoryAudit, list[AuditFinding], dict[str, PackAudit]]:
    game_dir = environment.path("game_dir")
    runtime_dir = environment.path("runtime_dir")
    hidden_root = runtime_dir / "disabled-packs"
    cache = artifact_cache_for(environment)
    packs: dict[str, PackAudit] = {}
    findings: list[AuditFinding] = []

    for raw_pack in ledger["packs"]:
        pack_id = str(raw_pack["id"])
        descriptor = descriptors[pack_id]
        enabled = raw_pack.get("enabled", True) is not False
        config_kind, config_count = _pack_config(raw_pack, descriptor)
        protocol: Literal["v2", "legacy", "invalid"]
        if descriptor.status == "plugin":
            protocol = "v2"
        elif descriptor.status == "legacy":
            protocol = "legacy"
        else:
            protocol = "invalid"
        packs[pack_id] = PackAudit(
            pack_id=pack_id,
            name=str(raw_pack["name"]),
            version=str(raw_pack["version"]),
            enabled=enabled,
            protocol=protocol,
            config_kind=config_kind,
            config_count=config_count,
            file_count=len(raw_pack["files"]),
        )

    relative_owners: dict[str, list[str]] = {}
    game_owners: dict[str, tuple[str, dict[str, Any]]] = {}
    expected_locations: dict[str, tuple[str, Path, dict[str, Any]]] = {}
    hidden_expected: set[str] = set()

    for raw_pack in ledger["packs"]:
        pack_id = str(raw_pack["id"])
        enabled = raw_pack.get("enabled", True) is not False
        for item in raw_pack["files"]:
            relative = _normalized_relative(str(item["path"]))
            relative_key = relative.casefold()
            relative_owners.setdefault(relative_key, []).append(pack_id)
            destination = (
                game_dir / relative
                if enabled
                else hidden_root / pack_id / relative
            )
            expected_locations[f"{pack_id}|{relative_key}"] = (
                pack_id,
                destination,
                item,
            )
            if enabled:
                game_owners[relative_key] = (pack_id, item)
            else:
                hidden_expected.add(_path_key(destination))

    for relative_key, owners in relative_owners.items():
        if len(owners) <= 1:
            continue
        for owner in owners:
            finding = AuditFinding(
                code="owned.path.duplicate",
                severity="error",
                message=f"多个插件声明了同一路径：{relative_key}（{', '.join(owners)}）",
                pack_id=owner,
                path=relative_key,
            )
            findings.append(finding)
            _add_pack_finding(packs, finding)

    top_levels: set[str] = set()
    for item in baseline.files.values():
        path = str(item.get("path", ""))
        if "/" in path:
            top_levels.add(path.split("/", 1)[0])
    for raw_pack in ledger["packs"]:
        for item in raw_pack["files"]:
            relative = _normalized_relative(str(item["path"]))
            if "/" in relative:
                top_levels.add(relative.split("/", 1)[0])
    top_levels.add("mod")

    discovered: dict[str, Path] = {}
    for top_level in sorted(top_levels, key=str.casefold):
        root = game_dir / top_level
        for path in _iter_files(root):
            discovered[_path_key(path)] = path

    managed_seen: set[str] = set()
    baseline_preserved = 0
    baseline_diverged_paths: list[str] = []
    manager_generated = 0
    launch_config_count = 0
    runtime_artifacts = 0
    unmanaged_paths: list[str] = []
    activation_key = _path_key(game_dir / RUNTIME_ACTIVATION_PATH)

    for key, path in sorted(discovered.items()):
        relative = path.relative_to(game_dir).as_posix()
        relative_key = relative.casefold()
        owner_entry = game_owners.get(relative_key)
        baseline_entry = baseline.files.get(relative_key)

        if key == activation_key:
            manager_generated += 1
            continue

        if owner_entry is not None:
            pack_id, ledger_file = owner_entry
            managed_seen.add(key)
            pack_audit = packs[pack_id]
            pack_audit.present_count += 1
            try:
                actual_sha = cache.sha256(path)
                actual_size = path.stat().st_size
            except OSError as exc:
                finding = AuditFinding(
                    code="managed.file.unreadable",
                    severity="error",
                    message=f"无法读取受管文件：{exc}",
                    pack_id=pack_id,
                    path=relative,
                )
                findings.append(finding)
                _add_pack_finding(packs, finding)
                continue
            if actual_size != int(ledger_file["size"]) or actual_sha != str(
                ledger_file["sha256"]
            ):
                finding = AuditFinding(
                    code="managed.file.changed",
                    severity="error",
                    message="受管文件内容与安装账本记录不一致",
                    pack_id=pack_id,
                    path=relative,
                )
                findings.append(finding)
                _add_pack_finding(packs, finding)
            else:
                pack_audit.matched_count += 1
            continue

        if baseline_entry is not None:
            try:
                actual_sha = cache.sha256(path)
            except OSError as exc:
                finding = AuditFinding(
                    code="baseline.file.unreadable",
                    severity="error",
                    message=f"无法读取基线文件：{exc}",
                    path=relative,
                )
                findings.append(finding)
                continue
            stored_sha = str(baseline_entry.get("sha256", ""))
            if baseline_entry.get("matches_source") is not True:
                baseline_diverged_paths.append(relative)
                code = (
                    "baseline.file.changed"
                    if actual_sha != stored_sha
                    else "baseline.file.diverged"
                )
                message = (
                    "基线来源文件已变化，且仍没有管理器插件声明该路径"
                    if code == "baseline.file.changed"
                    else "冻结基线时该文件已与源码归档不一致，且没有管理器插件声明该路径"
                )
                finding = AuditFinding(
                    code=code,
                    severity="error",
                    message=message,
                    path=relative,
                )
                findings.append(finding)
            elif actual_sha == stored_sha:
                baseline_preserved += 1
            else:
                finding = AuditFinding(
                    code="baseline.file.changed",
                    severity="error",
                    message="法魂基线文件已变化，但没有管理器插件声明该路径",
                    path=relative,
                )
                findings.append(finding)
            continue

        if relative_key.startswith("me3/") and path.suffix.casefold() == ".me3":
            launch_config_count += 1
            continue

        if _is_runtime_artifact(relative):
            runtime_artifacts += 1
            continue

        unmanaged_paths.append(relative)
        finding = AuditFinding(
            code="file.unmanaged",
            severity="error",
            message="文件不属于法魂基线、管理器插件或已知运行时产物",
            path=relative,
        )
        findings.append(finding)

    for pack_id, destination, item in expected_locations.values():
        key = _path_key(destination)
        if key in discovered and key in managed_seen:
            continue
        if pack_id == "" or destination.exists():
            continue
        relative = _normalized_relative(str(item["path"]))
        finding = AuditFinding(
            code="managed.file.missing",
            severity="error",
            message="安装账本记录的受管文件不存在",
            pack_id=pack_id,
            path=relative,
        )
        findings.append(finding)
        _add_pack_finding(packs, finding)

    stale_disabled_paths: list[str] = []
    for path in _iter_files(hidden_root):
        key = _path_key(path)
        if key in hidden_expected and key in discovered:
            managed_seen.add(key)
            continue
        relative = path.relative_to(hidden_root).as_posix()
        if key in hidden_expected:
            managed_seen.add(key)
            continue
        stale_disabled_paths.append(relative)
        finding = AuditFinding(
            code="disabled.file.stale",
            severity="error",
            message="停用区存在不属于当前停用插件的残留文件",
            path=f"disabled-packs/{relative}",
        )
        findings.append(finding)

    for raw_pack in ledger["packs"]:
        pack_id = str(raw_pack["id"])
        if raw_pack.get("enabled", True) is not False:
            continue
        for item in raw_pack["files"]:
            relative = _normalized_relative(str(item["path"]))
            hidden = hidden_root / pack_id / relative
            if not hidden.is_file():
                finding = AuditFinding(
                    code="disabled.file.missing",
                    severity="error",
                    message="停用插件的隐藏文件不存在",
                    pack_id=pack_id,
                    path=f"disabled-packs/{pack_id}/{relative}",
                )
                findings.append(finding)
                _add_pack_finding(packs, finding)
            else:
                pack_audit = packs[pack_id]
                pack_audit.present_count += 1
                try:
                    if (
                        hidden.stat().st_size == int(item["size"])
                        and cache.sha256(hidden) == str(item["sha256"])
                    ):
                        pack_audit.matched_count += 1
                    else:
                        finding = AuditFinding(
                            code="disabled.file.changed",
                            severity="error",
                            message="停用区文件与安装账本记录不一致",
                            pack_id=pack_id,
                            path=f"disabled-packs/{pack_id}/{relative}",
                        )
                        findings.append(finding)
                        _add_pack_finding(packs, finding)
                except OSError as exc:
                    finding = AuditFinding(
                        code="disabled.file.unreadable",
                        severity="error",
                        message=f"无法读取停用区文件：{exc}",
                        pack_id=pack_id,
                        path=f"disabled-packs/{pack_id}/{relative}",
                    )
                    findings.append(finding)
                    _add_pack_finding(packs, finding)

    cache.flush()
    managed_file_count = sum(pack.file_count for pack in packs.values())
    inventory = InventoryAudit(
        managed_file_count=managed_file_count,
        managed_present_count=sum(pack.present_count for pack in packs.values()),
        managed_hash_match_count=sum(pack.matched_count for pack in packs.values()),
        baseline_file_count=len(baseline.files),
        baseline_preserved_count=baseline_preserved,
        baseline_diverged_count=len(baseline_diverged_paths),
        manager_generated_count=manager_generated,
        launch_config_count=launch_config_count,
        runtime_artifact_count=runtime_artifacts,
        unmanaged_count=len(unmanaged_paths),
        stale_disabled_count=len(stale_disabled_paths),
        baseline_diverged_paths=tuple(baseline_diverged_paths[:100]),
        unmanaged_paths=tuple(unmanaged_paths[:100]),
        stale_disabled_paths=tuple(stale_disabled_paths[:100]),
    )
    return inventory, findings, packs


def _audit_profile(
    environment: EnvironmentSnapshot,
    ledger: dict[str, Any],
    *,
    findings: list[AuditFinding],
    packs: dict[str, PackAudit],
) -> tuple[bool, Path, str]:
    base_profile = environment.path("me3_profiles_dir") / str(ledger["base_profile"])
    generated_meta = ledger["generated_profile"]
    generated_path = environment.path("generated_profiles_dir") / str(
        generated_meta["file_name"]
    )
    try:
        registry = build_plugin_registry(environment, ledger)
        expected_text = render_managed_profile(
            base_profile,
            environment.path("game_dir"),
            ledger["packs"],
            environment.path("generated_profiles_dir"),
            require_existing=True,
            effective_pack_ids={
                plugin.pack_id for plugin in registry.plugins if plugin.effective_enabled
            },
            pack_order=[plugin.pack_id for plugin in registry.plugins],
        )
        expected_bytes = expected_text.encode("utf-8")
        expected_sha = hashlib.sha256(expected_bytes).hexdigest()
    except (OSError, ProfileBuildError) as exc:
        finding = AuditFinding(
            code="profile.render.failed",
            severity="error",
            message=f"无法按账本生成预期 Profile：{exc}",
        )
        findings.append(finding)
        return False, generated_path, ""

    ok = True
    if not generated_path.is_file():
        finding = AuditFinding(
            code="profile.missing",
            severity="error",
            message="生成的 managed Profile 不存在",
            path=generated_path.as_posix(),
        )
        findings.append(finding)
        return False, generated_path, expected_sha
    try:
        actual_bytes = generated_path.read_bytes()
    except OSError as exc:
        finding = AuditFinding(
            code="profile.unreadable",
            severity="error",
            message=f"无法读取 managed Profile：{exc}",
            path=generated_path.as_posix(),
        )
        findings.append(finding)
        return False, generated_path, expected_sha
    actual_sha = hashlib.sha256(actual_bytes).hexdigest()
    if actual_bytes != expected_bytes:
        finding = AuditFinding(
            code="profile.mismatch",
            severity="error",
            message="磁盘上的 managed Profile 与当前账本重新计算的结果不一致",
            path=generated_path.as_posix(),
        )
        findings.append(finding)
        ok = False
    if actual_sha != str(generated_meta["sha256"]):
        finding = AuditFinding(
            code="profile.ledger.mismatch",
            severity="error",
            message="managed Profile 的 SHA-256 与安装账本记录不一致",
            path=generated_path.as_posix(),
        )
        findings.append(finding)
        ok = False

    for raw_pack in ledger["packs"]:
        pack_id = str(raw_pack["id"])
        pack_audit = packs[pack_id]
        pack_audit.profile_referenced = raw_pack.get("enabled", True) is not False and bool(
            raw_pack.get("natives") or raw_pack.get("packages")
        )
    return ok, generated_path, actual_sha


def _audit_activation(
    environment: EnvironmentSnapshot,
    ledger: dict[str, Any],
    registry: PluginRegistry,
    profile_path: Path,
    profile_sha256: str,
    *,
    findings: list[AuditFinding],
    packs: dict[str, PackAudit],
) -> bool:
    audit_snapshot = (
        environment.path("runtime_dir")
        / "activation"
        / f"{profile_path.stem}.activation.json"
    )
    runtime_snapshot = environment.path("game_dir") / RUNTIME_ACTIVATION_PATH
    expected = activation_snapshot_document(
        registry,
        base_profile=str(ledger["base_profile"]),
        profile_file=profile_path.name,
        profile_sha256=profile_sha256,
    )
    ok = True
    loaded: dict[Path, dict[str, Any]] = {}
    for label, path in (("审计副本", audit_snapshot), ("运行时快照", runtime_snapshot)):
        if not path.is_file():
            finding = AuditFinding(
                code="activation.missing",
                severity="error",
                message=f"插件激活快照缺失（{label}）",
                path=path.as_posix(),
            )
            findings.append(finding)
            ok = False
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            finding = AuditFinding(
                code="activation.unreadable",
                severity="error",
                message=f"插件激活快照无法读取（{label}）：{exc}",
                path=path.as_posix(),
            )
            findings.append(finding)
            ok = False
            continue
        errors = validate_data(raw, ProtocolKind.ACTIVATION_SNAPSHOT)
        if errors:
            finding = AuditFinding(
                code="activation.invalid",
                severity="error",
                message=f"插件激活快照不符合协议（{label}）：{'；'.join(errors[:3])}",
                path=path.as_posix(),
            )
            findings.append(finding)
            ok = False
            continue
        loaded[path] = raw

    if audit_snapshot in loaded and runtime_snapshot in loaded:
        if audit_snapshot.read_bytes() != runtime_snapshot.read_bytes():
            finding = AuditFinding(
                code="activation.copy.mismatch",
                severity="error",
                message="审计副本与游戏内 activation.json 不一致",
            )
            findings.append(finding)
            ok = False
        actual = loaded[runtime_snapshot]
        comparable = dict(expected)
        comparable["generated_at"] = actual.get("generated_at")
        if actual != comparable:
            finding = AuditFinding(
                code="activation.content.mismatch",
                severity="error",
                message="activation.json 与当前账本和插件清单重新计算的结果不一致",
            )
            findings.append(finding)
            ok = False
            actual_plugins = {
                str(item.get("pack_id")): item
                for item in actual.get("plugins", [])
                if isinstance(item, dict)
            }
            expected_plugins = {
                str(item["pack_id"]): item for item in expected["plugins"]
            }
            for pack_id, expected_plugin in expected_plugins.items():
                actual_plugin = actual_plugins.get(pack_id)
                if actual_plugin != expected_plugin:
                    pack_finding = AuditFinding(
                        code="activation.pack.mismatch",
                        severity="error",
                        message="该插件在激活快照中的状态与账本不一致",
                        pack_id=pack_id,
                    )
                    findings.append(pack_finding)
                    _add_pack_finding(packs, pack_finding)

        activation_by_pack = {
            str(item.get("pack_id")): item
            for item in actual.get("plugins", [])
            if isinstance(item, dict)
        }
        for pack_id, pack_audit in packs.items():
            item = activation_by_pack.get(pack_id)
            if item is not None:
                pack_audit.activation_effective = bool(item.get("effective_enabled"))
    return ok


def _find_storage_items(
    storage: StorageInventory,
    source_name: str,
) -> list[Any]:
    wanted = Path(source_name).name.casefold()
    return [
        item
        for item in storage.items
        if item.kind == "input_archive"
        and (item.name.casefold() == wanted or item.path.name.casefold() == wanted)
    ]


def _library_archives(
    environment: EnvironmentSnapshot,
    source_name: str,
) -> list[Path]:
    root = environment.path("mod_library_dir") / "packs"
    if not root.is_dir() or not source_name:
        return []
    wanted = Path(source_name).name.casefold()
    return [
        path
        for path in root.iterdir()
        if path.is_file() and path.name.casefold() == wanted
    ]


def _audit_storage(
    environment: EnvironmentSnapshot,
    ledger: dict[str, Any],
    packs: dict[str, PackAudit],
    *,
    findings: list[AuditFinding],
) -> dict[str, Any]:
    try:
        storage = scan_managed_storage(environment, ledger)
    except OSError as exc:
        finding = AuditFinding(
            code="storage.scan.failed",
            severity="error",
            message=f"无法扫描归档和备份：{exc}",
        )
        findings.append(finding)
        return {
            "item_count": 0,
            "in_use_count": 0,
            "reclaimable_count": 0,
            "scan_error_count": 1,
        }

    backup_root = environment.path("runtime_dir") / "install-backups"
    for raw_pack in ledger["packs"]:
        pack_id = str(raw_pack["id"])
        pack_audit = packs[pack_id]
        source = raw_pack.get("source", {})
        source_name = (
            str(source.get("file_name", "")) if isinstance(source, dict) else ""
        )
        library_matches = _library_archives(environment, source_name)
        pack_audit.source_archived = bool(
            source_name
            and (
                _find_storage_items(storage, source_name)
                or library_matches
            )
        )
        if not pack_audit.source_archived:
            finding = AuditFinding(
                code="storage.source.missing",
                severity="warning",
                message=f"未在输入归档中找到原始来源：{source_name or '(未知)'}",
                pack_id=pack_id,
            )
            findings.append(finding)
            _add_pack_finding(packs, finding)

        for item in raw_pack["files"]:
            raw_backup = item.get("backup")
            if item.get("action") != "replaced":
                continue
            if not isinstance(raw_backup, str) or not raw_backup:
                finding = AuditFinding(
                    code="storage.backup.missing_record",
                    severity="error",
                    message="覆盖型文件缺少覆盖前备份记录",
                    pack_id=pack_id,
                    path=str(item.get("path")),
                )
                findings.append(finding)
                _add_pack_finding(packs, finding)
                pack_audit.backup_complete = False
                continue
            backup = backup_root / _normalized_relative(raw_backup)
            if not backup.is_file():
                finding = AuditFinding(
                    code="storage.backup.missing",
                    severity="error",
                    message="覆盖型文件的安装前备份不存在",
                    pack_id=pack_id,
                    path=str(item.get("path")),
                )
                findings.append(finding)
                _add_pack_finding(packs, finding)
                pack_audit.backup_complete = False

    return {
        "item_count": storage.total_count,
        "in_use_count": storage.in_use_count,
        "reclaimable_count": storage.reclaimable_count,
        "total_size_bytes": storage.total_size_bytes,
        "reclaimable_size_bytes": storage.reclaimable_size_bytes,
        "scan_error_count": len(storage.scan_errors),
        "library_archive_count": sum(
            1
            for path in (environment.path("mod_library_dir") / "packs").glob("*")
            if path.is_file()
        )
        if (environment.path("mod_library_dir") / "packs").is_dir()
        else 0,
    }


def _audit_launch_entries(
    environment: EnvironmentSnapshot,
    *,
    findings: list[AuditFinding],
) -> tuple[dict[str, Any], ...]:
    snapshot = scan_launch_entries(environment)
    rows: list[dict[str, Any]] = []
    manager_entries = 0
    for entry in snapshot.entries:
        manager_managed = (
            entry.linked
            and "er-mod-manager" in entry.reason.casefold()
        )
        manager_entries += int(manager_managed)
        row = {
            "name": entry.name,
            "path": entry.path.as_posix(),
            "status": entry.status,
            "status_label": entry.status_label,
            "source": entry.source_label,
            "manager_managed": manager_managed,
            "reason": entry.reason,
        }
        rows.append(row)
        if entry.exists and entry.linked and not manager_managed:
            findings.append(
                AuditFinding(
                    code="launch.entry.bypass",
                    severity="warning",
                    message=f"启动入口 {entry.name} 没有证据表明会先经过管理器重建 Profile",
                    path=entry.path.as_posix(),
                )
            )
        elif entry.exists and not entry.linked:
            findings.append(
                AuditFinding(
                    code="launch.entry.unrecognized",
                    severity="warning",
                    message=f"启动入口尚未接入管理器：{entry.name}",
                    path=entry.path.as_posix(),
                )
            )
    if manager_entries == 0:
        findings.append(
            AuditFinding(
                code="launch.manager_entry.missing",
                severity="warning",
                message="没有发现通过 er-mod-manager 启动的管理器入口",
            )
        )
    if snapshot.error:
        findings.append(
            AuditFinding(
                code="launch.scan.error",
                severity="warning",
                message=snapshot.error,
            )
        )
    return tuple(rows)


def run_management_audit(
    environment: EnvironmentSnapshot,
    *,
    baseline_archives: tuple[Path, ...] = (),
    refresh_baseline: bool = False,
) -> ManagementAuditReport:
    """Audit whether every installed pack is discoverable and controlled by the manager."""

    if not environment.ready:
        missing = "、".join(status.label for status in environment.required_missing)
        raise ManagementAuditError(f"运行环境不完整，缺少：{missing}")
    try:
        ledger = load_pack_ledger(environment)
    except PackInstallError as exc:
        raise ManagementAuditError(f"安装账本无效：{exc}") from exc
    if ledger is None:
        raise ManagementAuditError("安装账本不存在")

    cache = artifact_cache_for(environment)
    registry = build_plugin_registry(environment, ledger, cache=cache)
    try:
        baseline = ensure_baseline_manifest(
            environment,
            baseline_archives,
            refresh=refresh_baseline,
            cache=cache,
        )
    except BaselineError as exc:
        raise ManagementAuditError(str(exc)) from exc

    descriptors = {descriptor.pack_id: descriptor for descriptor in registry.plugins}
    inventory, findings, packs = _scan_runtime_and_game_files(
        environment=environment,
        ledger=ledger,
        baseline=baseline,
        descriptors=descriptors,
    )

    for descriptor in registry.plugins:
        for diagnostic in descriptor.diagnostics:
            finding = AuditFinding(
                code=f"plugin.{diagnostic.code}",
                severity=diagnostic.severity,
                message=diagnostic.message,
                pack_id=descriptor.pack_id,
                path=diagnostic.path,
            )
            findings.append(finding)
            _add_pack_finding(packs, finding)

    profile_ok, profile_path, profile_sha256 = _audit_profile(
        environment,
        ledger,
        findings=findings,
        packs=packs,
    )
    activation_ok = _audit_activation(
        environment,
        ledger,
        registry,
        profile_path,
        profile_sha256,
        findings=findings,
        packs=packs,
    )
    storage_summary = _audit_storage(
        environment,
        ledger,
        packs,
        findings=findings,
    )
    launch_entries = _audit_launch_entries(environment, findings=findings)

    for pack in packs.values():
        if pack.protocol == "legacy" and pack.config_count:
            finding = AuditFinding(
                code="config.legacy.unbound",
                severity="warning",
                message=(
                    f"传统包包含 {pack.config_count} 个配置候选文件，"
                    "尚未通过 V2 配置 schema 接入结构化编辑器"
                ),
                pack_id=pack.pack_id,
            )
            pack.findings.append(finding)
            findings.append(finding)
        pack.conclusion = _conclusion(pack.findings)

    if any(finding.severity == "error" for finding in findings):
        conclusion: AuditConclusion = "BLOCKED"
    elif any(finding.severity == "warning" for finding in findings):
        conclusion = "WARN"
    else:
        conclusion = "PASS"

    return ManagementAuditReport(
        generated_at=_utc_now(),
        config_path=environment.config_path.as_posix(),
        workspace_dir=environment.path("workspace_dir").as_posix(),
        game_dir=environment.path("game_dir").as_posix(),
        baseline=baseline,
        packs=tuple(packs.values()),
        inventory=inventory,
        profile_ok=profile_ok,
        activation_ok=activation_ok,
        storage=storage_summary,
        launch_entries=launch_entries,
        findings=tuple(findings),
        conclusion=conclusion,
    )


def render_audit_markdown(report: ManagementAuditReport) -> str:
    summary = report.to_dict()["summary"]
    lines = [
        "# 模组管理覆盖审计",
        "",
        f"- 生成时间：{report.generated_at}",
        f"- 结论：**{report.conclusion}**",
        (
            f"- 插件：{summary['pack_count']} 个，启用 {summary['enabled_count']}，"
            f"停用 {summary['disabled_count']}"
        ),
        (
            f"- 协议：V2 {summary['v2_count']}，传统 {summary['legacy_count']}，"
            f"无效 {summary['invalid_count']}"
        ),
        (
            f"- 结果：PASS {summary['pass_count']}，WARN {summary['warn_count']}，"
            f"BLOCKED {summary['blocked_count']}"
        ),
        f"- Profile 一致：{'是' if report.profile_ok else '否'}",
        f"- 激活快照一致：{'是' if report.activation_ok else '否'}",
        (
            f"- 受管文件：{report.inventory.managed_hash_match_count}/"
            f"{report.inventory.managed_file_count} 哈希匹配"
        ),
        f"- 基线来源偏离且未被插件接管：{report.inventory.baseline_diverged_count}",
        f"- 未受管文件：{report.inventory.unmanaged_count}",
        f"- 停用区残留：{report.inventory.stale_disabled_count}",
        "",
        "## 插件结果",
        "",
        "| 插件 | 版本 | 状态 | 协议 | 配置 | 文件 | 激活 | 结论 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for pack in report.packs:
        activation = (
            "未适用"
            if pack.activation_effective is None
            else ("有效" if pack.activation_effective else "未生效")
        )
        lines.append(
            f"| {pack.pack_id} | {pack.version} | "
            f"{'启用' if pack.enabled else '停用'} | {pack.protocol} | "
            f"{pack.config_kind} | {pack.matched_count}/{pack.file_count} | "
            f"{activation} | {pack.conclusion} |"
        )

    errors = [item for item in report.findings if item.severity == "error"]
    warnings = [item for item in report.findings if item.severity == "warning"]
    if errors:
        lines.extend(["", "## 阻断问题", ""])
        lines.extend(
            f"- `{item.code}` {item.message}"
            + (f"（{item.path}）" if item.path else "")
            for item in errors[:80]
        )
    if warnings:
        lines.extend(["", "## 警告", ""])
        lines.extend(
            f"- `{item.code}` {item.message}"
            + (f"（{item.path}）" if item.path else "")
            for item in warnings[:80]
        )
    lines.append("")
    return "\n".join(lines)


def write_audit_report(
    report: ManagementAuditReport,
    output_dir: Path,
) -> tuple[Path, Path]:
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    base_name = f"{stamp}-{uuid.uuid4().hex[:6]}"
    json_path = output_dir / f"{base_name}.json"
    markdown_path = output_dir / f"{base_name}.md"
    json_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    markdown_path.write_text(
        render_audit_markdown(report),
        encoding="utf-8",
        newline="\n",
    )
    return json_path, markdown_path
