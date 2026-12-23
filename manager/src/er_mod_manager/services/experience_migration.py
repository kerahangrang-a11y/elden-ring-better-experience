from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from er_mod_manager.protocols import (
    ProtocolKind,
    load_document,
    validate_data,
)
from er_mod_manager.services.activations import RUNTIME_ACTIVATION_PATH
from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.ini_config import (
    IniEntry,
    format_field_value,
    parse_ini_entries,
)
from er_mod_manager.services.installer import (
    PACK_ID_PATTERN,
    SEMVER_PATTERN,
    PackInstallError,
    delete_disabled_pack,
    install_pack,
    load_pack_ledger,
    rebuild_managed_profile,
    running_game_processes,
    set_pack_enabled,
)
from er_mod_manager.services.pack_files import (
    read_pack_text_file,
    save_pack_text_file,
)
from er_mod_manager.services.plugin_schemas import PluginConfigSchema, PluginSchemaError
from er_mod_manager.services.plugins import build_plugin_registry
from er_mod_manager.services.profile_builder import file_sha256

CORE_PACK_ID = "better-exp-core"
OLD_ATTRACTION_PACK_ID = "better-exp-spirit-ash-attraction"
ASH_ENCOUNTERS_PACK_ID = "better-exp-ash-encounters"
OLD_CAMEO_PACK_ID = "better-exp-cameo-intel"
BOSS_REINFORCEMENTS_PACK_ID = "better-exp-boss-reinforcements"
BOSS_PRIORITY_PLANS_PACK_ID = "better-exp-boss-priority-plans"

OLD_BOSS_INI_PATH = "mod/dll/BetterExperience.BossReinforcements.ini"
NEW_BOSS_PRIORITY_INI_PATH = "mod/dll/BetterExperience.BossPriorityPlans.ini"
PRIORITY_PLANS_INI_PATH = "mod/dll/BetterExperience.BossReinforcements.Plans.ini"

CONFIG_SOURCE_OVERRIDES = {
    (
        "better-exp-persistent-buffs",
        "mod/dll/PersistentBuffs.ini",
    ): (
        "better-exp-persistent-buffs",
        "mod/dll/BetterExperience.PersistentBuffs.ini",
    ),
    (
        "better-exp-infinite-weapon-buffs",
        "mod/dll/InfiniteWeaponBuffs.ini",
    ): (
        "better-exp-infinite-weapon-buffs",
        "mod/dll/BetterExperience.InfiniteWeaponBuffs.ini",
    ),
}

PRIORITY_PLANS_ENABLED_RULE = "PriorityPlansEnabled"
PRIORITY_PLANS_DELETE_MESSAGE = (
    "1.03 通过独立 better-exp-boss-priority-plans 包控制重点方案启停；"
    "旧 PriorityPlansEnabled 总开关不迁移"
)
PRIORITY_PLAN_UPGRADE_MESSAGE = (
    "1.03 最终严格区域等级补丁：旧默认方案更新为同级区域单位；"
    "用户自定义方案保持不变"
)
LEGACY_PRIORITY_PLAN_UPGRADES = {
    ("priorityplan.malenia", "schemea"): (
        "A:38000000, A:38000040, B:38000052:cameo",
        "A:38000056, A:38001056, B:38000056:cameo",
    ),
    ("priorityplan.malenia", "schemeb"): (
        "A:38001040, A:38001052, B:38001056:cameo",
        "A:38001056, A:38000056, B:38001056:cameo",
    ),
    ("priorityplan.malenia", "schemec"): (
        "A:38000056, A:38001040, B:38000031:cameo",
        "A:38000056, A:38000056, B:38001056:cameo",
    ),
    ("priorityplan.radahn", "schemea"): (
        "A:30000014, A:30000114, B:30100014:cameo:corrupt",
        "A:43740040, A:43140041, B:43540040:cameo:corrupt",
    ),
    ("priorityplan.radahn", "schemeb"): (
        "A:30000214, A:30000614, B:30100114:cameo:corrupt",
        "A:43740540, A:43140340, B:43541040:cameo:corrupt",
    ),
    ("priorityplan.radahn", "schemec"): (
        "A:30001014, A:30001114, B:30100140:cameo:corrupt",
        "A:43741040, A:43141040, B:43541140:cameo:corrupt",
    ),
}

RUNTIME_ROLLBACK_ROOTS = (
    "install-backups",
    "disabled-packs",
    "pack-file-backups",
    "pack-file-originals",
)


class ExperienceMigrationError(PackInstallError):
    """Raised when the experience-series migration cannot be applied safely."""


@dataclass(frozen=True)
class ExperiencePackage:
    id: str
    name: str
    version: str
    file_name: str
    archive_path: Path
    size: int
    sha256: str
    file_paths: tuple[str, ...]


@dataclass(frozen=True)
class ExperiencePackageIndex:
    path: Path
    release: str
    packages: tuple[ExperiencePackage, ...]

    def by_id(self) -> dict[str, ExperiencePackage]:
        return {package.id: package for package in self.packages}


@dataclass(frozen=True)
class DefaultField:
    section: str
    key: str
    formatted_value: str


@dataclass(frozen=True)
class TargetConfigSpec:
    relative_path: str
    schema_relative_path: str
    schema: PluginConfigSchema
    default_fields: tuple[DefaultField, ...]


@dataclass(frozen=True)
class TargetPackageSpec:
    package: ExperiencePackage
    plugin_id: str
    config_files: tuple[TargetConfigSpec, ...]


@dataclass(frozen=True)
class IniKeyRule:
    category: Literal["keep", "rename", "split", "delete", "upgrade"]
    targets: tuple[tuple[str, str], ...] = ()
    message: str = ""
    replacements: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class PackageAction:
    package_id: str
    operation: Literal["install", "upgrade"]
    version: str
    source: Path
    source_sha256: str
    replace: bool
    enabled_after: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "package",
            "pack_id": self.package_id,
            "operation": self.operation,
            "version": self.version,
            "source": str(self.source),
            "sha256": self.source_sha256,
            "replace": self.replace,
            "enabled_after": self.enabled_after,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class ConfigMigration:
    target_pack_id: str
    target_path: str
    source_pack_id: str
    source_path: str
    desired_text: str
    diagnostics: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        category_counts = Counter(item["category"] for item in self.diagnostics)
        return {
            "kind": "config",
            "pack_id": self.target_pack_id,
            "path": self.target_path,
            "source_pack_id": self.source_pack_id,
            "source_path": self.source_path,
            "diagnostic_counts": dict(sorted(category_counts.items())),
            "diagnostics": [dict(item) for item in self.diagnostics],
        }


@dataclass(frozen=True)
class ExperienceMigrationPlan:
    environment: EnvironmentSnapshot
    index: ExperiencePackageIndex
    initial_ledger: dict[str, Any]
    package_actions: tuple[PackageAction, ...]
    disable_cameo: bool
    disable_attraction: bool
    remove_attraction: bool
    disable_targets_after: tuple[str, ...]
    config_migrations: tuple[ConfigMigration, ...]
    verify_target_ids: tuple[str, ...]
    requested_packs: tuple[str, ...]
    already_migrated: bool

    def to_dict(self) -> dict[str, Any]:
        actions: list[dict[str, Any]] = []
        if self.disable_cameo:
            actions.append(
                {
                    "kind": "disable",
                    "pack_id": OLD_CAMEO_PACK_ID,
                    "reason": "Core 接管 mod/cameo_intel；旧兼容壳停用并保留账本记录",
                }
            )
        if self.disable_attraction:
            actions.append(
                {
                    "kind": "disable",
                    "pack_id": OLD_ATTRACTION_PACK_ID,
                    "reason": "先停用旧骨灰吸引包，避免移动新骨灰遭遇 INI",
                }
            )
        actions.extend(action.to_dict() for action in self.package_actions)
        for pack_id in self.disable_targets_after:
            actions.append(
                {
                    "kind": "disable",
                    "pack_id": pack_id,
                    "reason": "继承旧 better-exp-spirit-ash-attraction 的停用状态",
                }
            )
        if self.remove_attraction:
            actions.append(
                {
                    "kind": "remove-compat",
                    "pack_id": OLD_ATTRACTION_PACK_ID,
                    "reason": "新包已接管配置；移除旧包文件所有权，保留备份与输入归档",
                }
            )
        actions.extend(item.to_dict() for item in self.config_migrations)
        return {
            "kind": "experience-migration-report",
            "schema_version": 1,
            "status": "already-migrated" if self.already_migrated else "planned",
            "release": self.index.release,
            "package_index": str(self.index.path),
            "ledger_path": str(_ledger_path(self.environment)),
            "applied": False,
            "already_migrated": self.already_migrated,
            "requested_packs": list(self.requested_packs),
            "verify_target_ids": list(self.verify_target_ids),
            "actions": actions,
        }


@dataclass(frozen=True)
class ExperienceMigrationResult:
    applied: bool
    already_migrated: bool
    report: dict[str, Any]
    report_path: Path | None
    snapshot_dir: Path | None


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _ledger_path(environment: EnvironmentSnapshot) -> Path:
    return environment.path("workspace_dir") / "state" / "installed-packs.json"


def _safe_relative_path(value: str) -> bool:
    normalized = value.replace("\\", "/")
    if not normalized or normalized.startswith("/") or ":" in normalized:
        return False
    return all(part not in {"", ".", ".."} for part in normalized.split("/"))


def _require_string(document: dict[str, Any], key: str, context: str) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ExperienceMigrationError(f"{context} 缺少有效字段：{key}")
    return value


def load_experience_package_index(index_path: Path) -> ExperiencePackageIndex:
    path = Path(index_path).resolve()
    if not path.is_file():
        raise ExperienceMigrationError(f"包索引不存在：{path}")
    try:
        document = load_document(path)
    except Exception as exc:
        raise ExperienceMigrationError(f"无法读取包索引 {path}: {exc}") from exc
    if not isinstance(document, dict):
        raise ExperienceMigrationError("包索引必须是 JSON 对象")
    if document.get("schema_version") != 1:
        raise ExperienceMigrationError("包索引 schema_version 必须为 1")
    release = _require_string(document, "release", "包索引")
    raw_packages = document.get("packages")
    if not isinstance(raw_packages, list) or not raw_packages:
        raise ExperienceMigrationError("包索引必须包含非空 packages 列表")

    packages: list[ExperiencePackage] = []
    seen_ids: set[str] = set()
    for index, raw_package in enumerate(raw_packages):
        context = f"packages[{index}]"
        if not isinstance(raw_package, dict):
            raise ExperienceMigrationError(f"{context} 必须是对象")
        package_id = _require_string(raw_package, "id", context)
        if not PACK_ID_PATTERN.fullmatch(package_id):
            raise ExperienceMigrationError(f"{context} 的 id 无效：{package_id}")
        if package_id in seen_ids:
            raise ExperienceMigrationError(f"包索引包含重复 id：{package_id}")
        seen_ids.add(package_id)
        name = _require_string(raw_package, "name", context)
        version = _require_string(raw_package, "version", context)
        if not SEMVER_PATTERN.fullmatch(version):
            raise ExperienceMigrationError(f"{context} 的版本无效：{version}")
        file_name = _require_string(raw_package, "file", context)
        if not _safe_relative_path(file_name):
            raise ExperienceMigrationError(f"{context} 的文件路径不安全：{file_name}")
        archive_path = (path.parent / file_name).resolve()
        if path.parent.resolve() not in archive_path.parents:
            raise ExperienceMigrationError(f"{context} 的文件越出包索引目录：{file_name}")
        if not archive_path.is_file():
            raise ExperienceMigrationError(f"包文件不存在：{archive_path}")
        raw_size = raw_package.get("size")
        if not isinstance(raw_size, int) or raw_size < 0:
            raise ExperienceMigrationError(f"{context} 的 size 无效")
        if archive_path.stat().st_size != raw_size:
            raise ExperienceMigrationError(
                f"包文件大小与索引不一致：{archive_path.name}"
            )
        sha256 = _require_string(raw_package, "sha256", context).casefold()
        if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
            raise ExperienceMigrationError(f"{context} 的 sha256 无效")
        actual_sha256 = file_sha256(archive_path)
        if actual_sha256 != sha256:
            raise ExperienceMigrationError(f"包文件哈希与索引不一致：{archive_path.name}")
        raw_files = raw_package.get("files")
        if not isinstance(raw_files, list):
            raise ExperienceMigrationError(f"{context} 缺少 files 列表")
        file_paths: list[str] = []
        for raw_file in raw_files:
            if not isinstance(raw_file, dict):
                raise ExperienceMigrationError(f"{context}.files 条目必须是对象")
            relative_path = _require_string(raw_file, "path", f"{context}.files")
            if not _safe_relative_path(relative_path):
                raise ExperienceMigrationError(
                    f"{context}.files 路径不安全：{relative_path}"
                )
            file_paths.append(relative_path.replace("\\", "/"))
        packages.append(
            ExperiencePackage(
                id=package_id,
                name=name,
                version=version,
                file_name=file_name,
                archive_path=archive_path,
                size=raw_size,
                sha256=sha256,
                file_paths=tuple(file_paths),
            )
        )
    return ExperiencePackageIndex(path=path, release=release, packages=tuple(packages))


def _read_archive_member(
    archive: zipfile.ZipFile,
    members: dict[str, str],
    prefix: str,
    relative_path: str,
) -> bytes:
    normalized = relative_path.replace("\\", "/").lstrip("/")
    candidate = f"{prefix}mod/{normalized}"
    actual = members.get(candidate)
    if actual is None:
        raise ExperienceMigrationError(f"包内缺少文件：{candidate}")
    return archive.read(actual)


def _archive_target_spec(package: ExperiencePackage) -> TargetPackageSpec:
    try:
        with zipfile.ZipFile(package.archive_path) as archive:
            member_names = tuple(archive.namelist())
            members = {name.replace("\\", "/"): name for name in member_names}
            manifest_candidates: list[tuple[str, dict[str, Any]]] = []
            for normalized, actual in members.items():
                if not normalized.endswith("/plugin.json") and normalized != "plugin.json":
                    continue
                try:
                    document = json.loads(archive.read(actual).decode("utf-8-sig"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if (
                    isinstance(document, dict)
                    and document.get("kind") == "plugin-manifest"
                    and document.get("id") == package.id
                ):
                    manifest_candidates.append((normalized, document))
            if len(manifest_candidates) != 1:
                raise ExperienceMigrationError(
                    f"包 {package.id} 应包含且仅包含一个匹配插件清单，实际 {len(manifest_candidates)} 个"
                )
            manifest_name, manifest = manifest_candidates[0]
            manifest_errors = validate_data(manifest, ProtocolKind.PLUGIN_MANIFEST)
            if manifest_errors:
                raise ExperienceMigrationError(
                    f"包 {package.id} 插件清单无效：{'；'.join(manifest_errors[:4])}"
                )
            marker = "mod/plugins/"
            marker_index = manifest_name.rfind(marker)
            if marker_index < 0:
                raise ExperienceMigrationError(
                    f"包 {package.id} 的插件清单不在 mod/plugins 下"
                )
            prefix = manifest_name[:marker_index]
            config_specs: list[TargetConfigSpec] = []
            for config in manifest.get("config_files", []):
                if not isinstance(config, dict):
                    continue
                config_path = str(config.get("path", ""))
                schema_path = str(config.get("schema_path", ""))
                if not _safe_relative_path(config_path) or not _safe_relative_path(schema_path):
                    raise ExperienceMigrationError(
                        f"包 {package.id} 的配置路径不安全"
                    )
                schema_bytes = _read_archive_member(
                    archive,
                    members,
                    prefix,
                    schema_path,
                )
                try:
                    schema_document = json.loads(schema_bytes.decode("utf-8-sig"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ExperienceMigrationError(
                        f"包 {package.id} 的配置 schema 无法解析：{schema_path}"
                    ) from exc
                if not isinstance(schema_document, dict):
                    raise ExperienceMigrationError(
                        f"包 {package.id} 的配置 schema 必须是对象"
                    )
                try:
                    schema = PluginConfigSchema.from_document(
                        Path(f"{package.archive_path}::{schema_path}"),
                        schema_document,
                        expected_plugin_id=str(manifest["id"]),
                        digest=hashlib.sha256(schema_bytes).hexdigest(),
                    )
                except PluginSchemaError as exc:
                    raise ExperienceMigrationError(str(exc)) from exc
                config_specs.append(
                    TargetConfigSpec(
                        relative_path=f"mod/{config_path}",
                        schema_relative_path=f"mod/{schema_path}",
                        schema=schema,
                        default_fields=_schema_default_fields(
                            schema_document,
                            schema,
                        ),
                    )
                )
    except zipfile.BadZipFile as exc:
        raise ExperienceMigrationError(f"包文件不是有效 ZIP：{package.archive_path}") from exc
    return TargetPackageSpec(
        package=package,
        plugin_id=str(manifest["id"]),
        config_files=tuple(config_specs),
    )


def _schema_default_fields(
    schema_document: dict[str, Any],
    schema: PluginConfigSchema,
) -> tuple[DefaultField, ...]:
    defaults: list[DefaultField] = []
    for group in schema_document.get("groups", []):
        if not isinstance(group, dict):
            continue
        for field in group.get("fields", []):
            if not isinstance(field, dict) or "default" not in field:
                continue
            section = str(field.get("section", ""))
            key = str(field.get("key", ""))
            if not section or not key:
                continue
            probe = IniEntry(
                line_index=0,
                section=section,
                key=key,
                value=str(field.get("default")),
                comments="",
            )
            match = schema.match(probe)
            if match is None:
                continue
            defaults.append(
                DefaultField(
                    section=section,
                    key=key,
                    formatted_value=format_field_value(
                        match.spec,
                        field.get("default"),
                    ),
                )
            )
    return tuple(defaults)


def _normalize_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _replace_key(line: str, new_key: str) -> str:
    left, separator, right = line.partition("=")
    if not separator:
        return line
    leading = left[: len(left) - len(left.lstrip(" \t"))]
    return f"{leading}{new_key}={right}"


def _insert_section_values(
    text: str,
    section: str,
    assignments: list[DefaultField],
) -> str:
    lines = text.split("\n")
    target_header_indices = [
        index
        for index, line in enumerate(lines)
        if line.strip().startswith("[")
        and line.strip().endswith("]")
        and line.strip()[1:-1].strip().casefold() == section.casefold()
    ]
    rendered = [f"{item.key}={item.formatted_value}" for item in assignments]
    if target_header_indices:
        header_index = target_header_indices[-1]
        end = len(lines)
        for index in range(header_index + 1, len(lines)):
            stripped = lines[index].strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                end = index
                break
        while end > header_index + 1 and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = rendered
        return "\n".join(lines)

    while lines and not lines[-1].strip():
        lines.pop()
    if lines:
        lines.append("")
    lines.append(f"[{section}]")
    lines.extend(rendered)
    lines.append("")
    return "\n".join(lines)


def merge_ini_for_schema(
    source_text: str,
    *,
    schema: PluginConfigSchema,
    default_fields: tuple[DefaultField, ...],
    rules: dict[tuple[str, str], IniKeyRule] | None = None,
    context: str,
) -> tuple[str, tuple[dict[str, Any], ...]]:
    normalized = _normalize_text(source_text)
    lines = normalized.split("\n")
    entries = parse_ini_entries(normalized)
    active_rules = rules or {}
    removed_lines: set[int] = set()
    replacements: dict[int, str] = {}
    insertions: dict[int, list[str]] = {}
    post_blocks: list[tuple[str, str, str]] = []
    diagnostics: list[dict[str, Any]] = []
    omitted_defaults: set[tuple[str, str]] = {
        key
        for key, rule in active_rules.items()
        if rule.category == "delete"
    }

    def add_diagnostic(
        entry: IniEntry,
        category: str,
        message: str,
    ) -> None:
        diagnostics.append(
            {
                "config": context,
                "section": entry.section,
                "key": entry.key,
                "category": category,
                "message": message,
            }
        )

    for entry in entries:
        rule_key = (entry.section.casefold(), entry.key.casefold())
        rule = active_rules.get(rule_key)
        if rule is not None and rule.category == "delete":
            removed_lines.add(entry.line_index)
            omitted_defaults.add(rule_key)
            add_diagnostic(
                entry,
                "delete",
                rule.message or "该旧键在 1.03 中删除",
            )
            continue
        if rule is not None and rule.category == "upgrade":
            normalized_value = _compact_ini_value(entry.value)
            replacement = next(
                (
                    new_value
                    for old_value, new_value in rule.replacements
                    if _compact_ini_value(old_value) == normalized_value
                ),
                None,
            )
            if replacement is None:
                add_diagnostic(
                    entry,
                    "keep",
                    "保留用户自定义方案值",
                )
            else:
                replacements[entry.line_index] = _replace_value(
                    lines[entry.line_index],
                    replacement,
                )
                add_diagnostic(
                    entry,
                    "upgrade",
                    rule.message or "旧默认值已升级",
                )
            continue
        if rule is not None and rule.category in {"rename", "split"}:
            if not rule.targets:
                raise ExperienceMigrationError(
                    f"配置迁移规则缺少目标键：{context} [{entry.section}] {entry.key}"
                )
            same_section_targets = [
                target
                for target in rule.targets
                if target[0].casefold() == entry.section.casefold()
            ]
            extra_lines: list[str] = []
            for target_section, target_key in rule.targets:
                if target_section.casefold() == entry.section.casefold():
                    if (
                        same_section_targets
                        and (target_section, target_key) == same_section_targets[0]
                    ):
                        replacements[entry.line_index] = _replace_key(
                            lines[entry.line_index],
                            target_key,
                        )
                    else:
                        extra_lines.append(
                            f"{target_key}"
                            f"={_line_part_after_equals(lines[entry.line_index])}"
                        )
                else:
                    post_blocks.append(
                        (
                            target_section,
                            target_key,
                            _line_part_after_equals(lines[entry.line_index]),
                        )
                    )
            if not same_section_targets:
                removed_lines.add(entry.line_index)
            if extra_lines:
                insertions[entry.line_index] = extra_lines
            add_diagnostic(
                entry,
                rule.category,
                rule.message or ("旧键已改名" if rule.category == "rename" else "旧键已拆分"),
            )
            continue
        if rule is not None and rule.category == "keep":
            add_diagnostic(
                entry,
                "keep",
                rule.message or "按显式迁移规则保留用户值",
            )
            continue

        match = schema.match(entry)
        if match is not None:
            add_diagnostic(
                entry,
                "keep",
                rule.message if rule is not None and rule.message else "保留用户值",
            )
            continue
        add_diagnostic(
            entry,
            "unknown",
            "新 schema 未声明此键；按迁移规则原样保留",
        )

    output_lines: list[str] = []
    for index, line in enumerate(lines):
        if index not in removed_lines:
            output_lines.append(replacements.get(index, line))
        if index in insertions:
            output_lines.extend(insertions[index])
    merged = "\n".join(output_lines)

    if post_blocks:
        grouped: dict[str, list[DefaultField]] = {}
        for section, key, remainder in post_blocks:
            grouped.setdefault(section, []).append(
                DefaultField(section=section, key=key, formatted_value=remainder)
            )
        for section, assignments in grouped.items():
            merged = _insert_section_values(merged, section, assignments)

    existing_entries = parse_ini_entries(merged)
    existing_keys = {
        (entry.section.casefold(), entry.key.casefold()) for entry in existing_entries
    }
    missing_by_section: dict[str, list[DefaultField]] = {}
    for field in default_fields:
        key = (field.section.casefold(), field.key.casefold())
        if key in existing_keys or key in omitted_defaults:
            continue
        missing_by_section.setdefault(field.section, []).append(field)
        existing_keys.add(key)
    for section, assignments in missing_by_section.items():
        merged = _insert_section_values(merged, section, assignments)
    return _normalize_text(merged), tuple(diagnostics)


def _line_part_after_equals(line: str) -> str:
    _left, separator, right = line.partition("=")
    if not separator:
        return ""
    return right.lstrip(" \t")


def _compact_ini_value(value: str) -> str:
    return "".join(value.split()).casefold()


def _replace_value(line: str, value: str) -> str:
    left, separator, _right = line.partition("=")
    if not separator:
        return line
    return f"{left}={value}"


def _special_rules(
    target_pack_id: str,
    target_path: str,
) -> dict[tuple[str, str], IniKeyRule]:
    rules: dict[tuple[str, str], IniKeyRule] = {}
    if target_pack_id in {
        BOSS_REINFORCEMENTS_PACK_ID,
        BOSS_PRIORITY_PLANS_PACK_ID,
    } and target_path in {OLD_BOSS_INI_PATH, NEW_BOSS_PRIORITY_INI_PATH}:
        rules[
            (
                "betterexperience.bossreinforcements",
                PRIORITY_PLANS_ENABLED_RULE.casefold(),
            )
        ] = IniKeyRule(
            category="delete",
            message=PRIORITY_PLANS_DELETE_MESSAGE,
        )
    if (
        target_pack_id == BOSS_PRIORITY_PLANS_PACK_ID
        and target_path == PRIORITY_PLANS_INI_PATH
    ):
        for key, (old_value, new_value) in LEGACY_PRIORITY_PLAN_UPGRADES.items():
            rules[key] = IniKeyRule(
                category="upgrade",
                message=PRIORITY_PLAN_UPGRADE_MESSAGE,
                replacements=((old_value, new_value),),
            )
    return rules


def _pack_map(ledger: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(pack["id"]): pack
        for pack in ledger.get("packs", [])
        if isinstance(pack, dict) and isinstance(pack.get("id"), str)
    }


def _pack_enabled(pack: dict[str, Any] | None) -> bool:
    return pack is None or pack.get("enabled", True) is not False


def _pack_file_paths(pack: dict[str, Any]) -> tuple[str, ...]:
    paths: list[str] = []
    for item in pack.get("files", []):
        if isinstance(item, dict) and isinstance(item.get("path"), str):
            paths.append(item["path"].replace("\\", "/"))
    return tuple(paths)


def _record_matches_package(
    ledger_pack: dict[str, Any] | None,
    package: ExperiencePackage,
) -> bool:
    if ledger_pack is None:
        return False
    source = ledger_pack.get("source")
    return (
        ledger_pack.get("version") == package.version
        and isinstance(source, dict)
        and source.get("sha256") == package.sha256
    )


def _find_config_source(
    *,
    target_pack_id: str,
    target_path: str,
    ledger_packs: dict[str, dict[str, Any]],
) -> tuple[str, str] | None:
    override = CONFIG_SOURCE_OVERRIDES.get((target_pack_id, target_path))
    if override is not None:
        source_pack_id, source_path = override
        source_pack = ledger_packs.get(source_pack_id)
        if source_pack is not None and source_path in _pack_file_paths(source_pack):
            return override
    if (
        target_pack_id == BOSS_PRIORITY_PLANS_PACK_ID
        and target_path == NEW_BOSS_PRIORITY_INI_PATH
        and BOSS_REINFORCEMENTS_PACK_ID in ledger_packs
        and OLD_BOSS_INI_PATH
        in _pack_file_paths(ledger_packs[BOSS_REINFORCEMENTS_PACK_ID])
    ):
        return BOSS_REINFORCEMENTS_PACK_ID, OLD_BOSS_INI_PATH

    candidate_ids = [target_pack_id]
    if (
        target_pack_id == ASH_ENCOUNTERS_PACK_ID
        and OLD_ATTRACTION_PACK_ID in ledger_packs
    ):
        candidate_ids.append(OLD_ATTRACTION_PACK_ID)
    for candidate_id in candidate_ids:
        candidate = ledger_packs.get(candidate_id)
        if candidate is None:
            continue
        if target_path in _pack_file_paths(candidate):
            return candidate_id, target_path
    return None


def _read_ledger_text(
    environment: EnvironmentSnapshot,
    pack_id: str,
    relative_path: str,
) -> str:
    try:
        return _normalize_text(
            read_pack_text_file(environment, pack_id, relative_path).text
        )
    except PackInstallError as exc:
        raise ExperienceMigrationError(
            f"无法读取旧配置 {pack_id}:{relative_path}：{exc}"
        ) from exc


def _normalize_requested_packs(
    requested: Iterable[str],
    target_ids: set[str],
    ledger_packs: dict[str, dict[str, Any]],
    *,
    allow_new_packages: bool = False,
) -> tuple[tuple[str, ...], set[str], bool, bool]:
    requested_tuple = tuple(dict.fromkeys(str(item) for item in requested))
    requested_targets: set[str] = set()
    request_cameo = False
    request_core = False
    for requested_id in requested_tuple:
        if requested_id == OLD_CAMEO_PACK_ID:
            if requested_id not in ledger_packs:
                raise ExperienceMigrationError(
                    f"请求迁移的包未安装：{requested_id}"
                )
            request_cameo = True
            continue
        if requested_id == OLD_ATTRACTION_PACK_ID:
            if requested_id not in ledger_packs:
                raise ExperienceMigrationError(
                    f"请求迁移的包未安装：{requested_id}"
                )
            requested_targets.add(ASH_ENCOUNTERS_PACK_ID)
            continue
        if requested_id == CORE_PACK_ID:
            if requested_id not in ledger_packs and not allow_new_packages:
                raise ExperienceMigrationError(
                    f"请求迁移的包未安装：{requested_id}"
                )
            request_core = True
            continue
        if requested_id not in target_ids:
            raise ExperienceMigrationError(f"未知的体验系列包：{requested_id}")
        if requested_id == ASH_ENCOUNTERS_PACK_ID:
            if (
                requested_id not in ledger_packs
                and OLD_ATTRACTION_PACK_ID not in ledger_packs
                and not allow_new_packages
            ):
                raise ExperienceMigrationError(
                    f"请求迁移的包未安装：{requested_id}"
                )
        elif requested_id not in ledger_packs and not allow_new_packages:
            raise ExperienceMigrationError(f"请求迁移的包未安装：{requested_id}")
        requested_targets.add(requested_id)

    if BOSS_REINFORCEMENTS_PACK_ID in requested_targets:
        if OLD_ATTRACTION_PACK_ID in ledger_packs:
            requested_targets.add(ASH_ENCOUNTERS_PACK_ID)
        if BOSS_PRIORITY_PLANS_PACK_ID in ledger_packs:
            requested_targets.add(BOSS_PRIORITY_PLANS_PACK_ID)
    return requested_tuple, requested_targets, request_core, request_cameo


def build_experience_migration_plan(
    environment: EnvironmentSnapshot,
    package_index: ExperiencePackageIndex,
    *,
    packs: Iterable[str] = (),
    initial_ledger: dict[str, Any] | None = None,
    allow_new_packages: bool = False,
) -> ExperienceMigrationPlan:
    if not environment.ready:
        missing = "、".join(status.label for status in environment.required_missing)
        raise ExperienceMigrationError(f"运行环境不完整，缺少：{missing}")
    ledger = load_pack_ledger(environment)
    if ledger is None and initial_ledger is not None:
        ledger = initial_ledger
    if not ledger:
        raise ExperienceMigrationError(f"安装账本不存在：{_ledger_path(environment)}")

    index_by_id = package_index.by_id()
    target_ids = set(index_by_id)
    ledger_packs = _pack_map(ledger)
    requested_tuple = tuple(dict.fromkeys(str(item) for item in packs))
    if requested_tuple:
        (
            requested_tuple,
            requested_targets,
            request_core,
            request_cameo,
        ) = _normalize_requested_packs(
            requested_tuple,
            target_ids,
            ledger_packs,
            allow_new_packages=allow_new_packages,
        )
        include_core = request_core or bool(requested_targets) or request_cameo
    else:
        requested_targets = {
            pack_id
            for pack_id in target_ids
            if pack_id != CORE_PACK_ID and pack_id in ledger_packs
        }
        if OLD_ATTRACTION_PACK_ID in ledger_packs:
            requested_targets.add(ASH_ENCOUNTERS_PACK_ID)
        include_core = (
            CORE_PACK_ID in ledger_packs
            or OLD_CAMEO_PACK_ID in ledger_packs
            or bool(requested_targets)
        )

    cameo_pack = ledger_packs.get(OLD_CAMEO_PACK_ID)
    attraction_pack = ledger_packs.get(OLD_ATTRACTION_PACK_ID)
    cameo_enabled = cameo_pack is not None and _pack_enabled(cameo_pack)

    target_specs: dict[str, TargetPackageSpec] = {}
    if CORE_PACK_ID in index_by_id:
        target_specs[CORE_PACK_ID] = _archive_target_spec(index_by_id[CORE_PACK_ID])
    for package_id in sorted(requested_targets):
        package = index_by_id.get(package_id)
        if package is None:
            raise ExperienceMigrationError(f"包索引缺少目标包：{package_id}")
        target_specs[package_id] = _archive_target_spec(package)

    package_actions: list[PackageAction] = []
    selected_package_ids = set(requested_targets)
    if include_core:
        selected_package_ids.add(CORE_PACK_ID)
    for package_id in sorted(selected_package_ids):
        package = index_by_id.get(package_id)
        if package is None:
            raise ExperienceMigrationError(f"包索引缺少目标包：{package_id}")
        existing = ledger_packs.get(package_id)
        reassert_core_resources = package_id == CORE_PACK_ID and cameo_enabled
        if _record_matches_package(existing, package) and not reassert_core_resources:
            continue
        if package_id == ASH_ENCOUNTERS_PACK_ID and existing is None:
            enabled_after = _pack_enabled(attraction_pack)
            reason = "安装新包并从旧 better-exp-spirit-ash-attraction 继承启停状态"
        elif existing is not None:
            enabled_after = _pack_enabled(existing)
            reason = (
                "停用旧 Cameo 后重新落盘 Core 共享资源"
                if reassert_core_resources
                else "沿用原 pack ID 升级并保留启停状态"
            )
        else:
            enabled_after = True
            reason = (
                "Core 接管共享资源并满足迁移模块依赖"
                if package_id == CORE_PACK_ID
                else "安装请求的体验系列模块"
            )
        package_actions.append(
            PackageAction(
                package_id=package_id,
                operation="upgrade" if existing is not None else "install",
                version=package.version,
                source=package.archive_path,
                source_sha256=package.sha256,
                replace=existing is not None,
                enabled_after=enabled_after,
                reason=reason,
            )
        )

    handle_attraction = attraction_pack is not None and (
        not requested_tuple or ASH_ENCOUNTERS_PACK_ID in requested_targets
    )
    disable_cameo = cameo_enabled
    disable_attraction = handle_attraction and _pack_enabled(attraction_pack)
    remove_attraction = handle_attraction
    disable_targets_after = tuple(
        sorted(
            action.package_id
            for action in package_actions
            if action.package_id == ASH_ENCOUNTERS_PACK_ID
            and action.operation == "install"
            and not action.enabled_after
        )
    )

    core_install_needed = any(
        action.package_id == CORE_PACK_ID for action in package_actions
    )

    triggered_target_ids = {action.package_id for action in package_actions}
    if remove_attraction and ASH_ENCOUNTERS_PACK_ID in target_specs:
        triggered_target_ids.add(ASH_ENCOUNTERS_PACK_ID)

    config_migrations: list[ConfigMigration] = []
    for target_pack_id in sorted(target_specs):
        spec = target_specs.get(target_pack_id)
        if spec is None:
            continue
        for config_spec in spec.config_files:
            source = _find_config_source(
                target_pack_id=target_pack_id,
                target_path=config_spec.relative_path,
                ledger_packs=ledger_packs,
            )
            if source is None:
                continue
            source_pack_id, source_path = source
            source_text = _read_ledger_text(
                environment,
                source_pack_id,
                source_path,
            )
            desired_text, diagnostics = merge_ini_for_schema(
                source_text,
                schema=config_spec.schema,
                default_fields=config_spec.default_fields,
                rules=_special_rules(target_pack_id, config_spec.relative_path),
                context=f"{target_pack_id}:{config_spec.relative_path}",
            )
            has_security_upgrade = any(
                diagnostic["category"] in {"delete", "upgrade"}
                for diagnostic in diagnostics
            )
            if target_pack_id not in triggered_target_ids:
                if not has_security_upgrade:
                    continue
                try:
                    current_target = read_pack_text_file(
                        environment,
                        target_pack_id,
                        config_spec.relative_path,
                    )
                except PackInstallError:
                    current_target = None
                if (
                    current_target is not None
                    and _normalize_text(current_target.text) == desired_text
                ):
                    continue
            config_migrations.append(
                ConfigMigration(
                    target_pack_id=target_pack_id,
                    target_path=config_spec.relative_path,
                    source_pack_id=source_pack_id,
                    source_path=source_path,
                    desired_text=desired_text,
                    diagnostics=diagnostics,
                )
            )

    verify_target_ids = set(triggered_target_ids)
    if include_core and CORE_PACK_ID in index_by_id:
        verify_target_ids.add(CORE_PACK_ID)
    if OLD_CAMEO_PACK_ID in ledger_packs and core_install_needed:
        verify_target_ids.add(CORE_PACK_ID)
    already_migrated = not (
        package_actions
        or disable_cameo
        or disable_attraction
        or remove_attraction
        or disable_targets_after
        or config_migrations
    )
    return ExperienceMigrationPlan(
        environment=environment,
        index=package_index,
        initial_ledger=ledger,
        package_actions=tuple(package_actions),
        disable_cameo=disable_cameo,
        disable_attraction=disable_attraction,
        remove_attraction=remove_attraction,
        disable_targets_after=disable_targets_after,
        config_migrations=tuple(config_migrations),
        verify_target_ids=tuple(sorted(verify_target_ids)),
        requested_packs=requested_tuple,
        already_migrated=already_migrated,
    )


def _is_allowed_snapshot_path(
    environment: EnvironmentSnapshot,
    path: Path,
) -> bool:
    resolved = path.resolve()
    allowed_roots = {
        environment.path("workspace_dir").resolve(),
        environment.path("game_dir").resolve(),
        environment.path("runtime_dir").resolve(),
        environment.path("generated_profiles_dir").resolve(),
        environment.path("me3_profiles_dir").resolve(),
    }
    if resolved == environment.config_path.resolve():
        return True
    return any(resolved == root or root in resolved.parents for root in allowed_roots)


def _ensure_child(root: Path, path: Path) -> None:
    resolved_root = root.resolve()
    resolved_path = path.resolve()
    if resolved_path == resolved_root or resolved_root not in resolved_path.parents:
        raise ExperienceMigrationError(f"拒绝清理越界路径：{resolved_path}")


def _remove_path_within(root: Path, path: Path) -> None:
    _ensure_child(root, path)
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path)


class _MigrationSnapshot:
    def __init__(
        self,
        *,
        environment: EnvironmentSnapshot,
        run_dir: Path,
        entries: list[dict[str, Any]],
        existing_dirs: set[str],
        runtime_children: dict[str, tuple[str, ...]],
        touched_paths: tuple[Path, ...],
    ) -> None:
        self.environment = environment
        self.run_dir = run_dir
        self.snapshot_dir = run_dir / "snapshot"
        self.entries = entries
        self.existing_dirs = existing_dirs
        self.runtime_children = runtime_children
        self.touched_paths = touched_paths

    @classmethod
    def create(
        cls,
        environment: EnvironmentSnapshot,
        run_dir: Path,
        paths: Iterable[Path],
    ) -> _MigrationSnapshot:
        unique_paths = sorted(
            {
                path.resolve() if path.exists() else Path(os.path.abspath(path))
                for path in paths
            },
            key=lambda item: str(item).casefold(),
        )
        for path in unique_paths:
            if not _is_allowed_snapshot_path(environment, path):
                raise ExperienceMigrationError(f"事务快照路径越界：{path}")
            if path.exists() and path.is_dir():
                raise ExperienceMigrationError(f"事务快照目标意外为目录：{path}")

        snapshot_dir = run_dir / "snapshot"
        files_dir = snapshot_dir / "files"
        files_dir.mkdir(parents=True, exist_ok=False)
        entries: list[dict[str, Any]] = []
        existing_dirs: set[str] = set()
        for path in unique_paths:
            for parent in path.parents:
                if parent.exists():
                    existing_dirs.add(str(parent).casefold())
            existed = path.is_file()
            backup_relative: str | None = None
            size: int | None = None
            sha256: str | None = None
            if existed:
                backup_relative = (
                    Path("files") / f"{len(entries):04d}" / path.name
                ).as_posix()
                backup_path = snapshot_dir / backup_relative
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, backup_path)
                size = path.stat().st_size
                sha256 = file_sha256(path)
                if file_sha256(backup_path) != sha256:
                    raise ExperienceMigrationError(f"事务快照校验失败：{path}")
            entries.append(
                {
                    "original_path": str(path),
                    "existed": existed,
                    "backup_relative": backup_relative,
                    "size": size,
                    "sha256": sha256,
                }
            )

        runtime_children: dict[str, tuple[str, ...]] = {}
        runtime_dir = environment.path("runtime_dir")
        for relative in RUNTIME_ROLLBACK_ROOTS:
            root = runtime_dir / relative
            children = (
                tuple(
                    sorted(
                        child.name
                        for child in root.iterdir()
                    )
                )
                if root.is_dir()
                else ()
            )
            runtime_children[relative] = children

        manifest = {
            "kind": "experience-migration-snapshot",
            "schema_version": 1,
            "created_at": _utc_now(),
            "entries": entries,
            "runtime_children": runtime_children,
        }
        (snapshot_dir / "snapshot-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return cls(
            environment=environment,
            run_dir=run_dir,
            entries=entries,
            existing_dirs=existing_dirs,
            runtime_children=runtime_children,
            touched_paths=tuple(unique_paths),
        )

    def restore(self) -> tuple[str, ...]:
        errors: list[str] = []
        for entry in reversed(self.entries):
            original = Path(entry["original_path"])
            try:
                if not _is_allowed_snapshot_path(self.environment, original):
                    raise ExperienceMigrationError(f"拒绝恢复越界路径：{original}")
                if entry["existed"]:
                    backup = self.snapshot_dir / str(entry["backup_relative"])
                    if not backup.is_file():
                        raise ExperienceMigrationError(f"快照文件缺失：{backup}")
                    expected = entry.get("sha256")
                    if expected and file_sha256(backup) != expected:
                        raise ExperienceMigrationError(f"快照哈希不一致：{backup}")
                    original.parent.mkdir(parents=True, exist_ok=True)
                    temp_path = original.with_name(
                        f".{original.name}.er-mm-rollback-{uuid.uuid4().hex}.tmp"
                    )
                    try:
                        shutil.copy2(backup, temp_path)
                        os.replace(temp_path, original)
                    finally:
                        temp_path.unlink(missing_ok=True)
                elif original.is_file() or original.is_symlink():
                    original.unlink(missing_ok=True)
            except (OSError, ValueError, ExperienceMigrationError) as exc:
                errors.append(f"{original}: {exc}")

        runtime_dir = self.environment.path("runtime_dir")
        for relative, original_children in self.runtime_children.items():
            root = runtime_dir / relative
            if not root.is_dir():
                continue
            original_set = set(original_children)
            try:
                for child in list(root.iterdir()):
                    if child.name in original_set:
                        continue
                    _remove_path_within(root, child)
            except (OSError, ValueError, ExperienceMigrationError) as exc:
                errors.append(f"{root}: {exc}")

        existing = {
            Path(item) for item in self.existing_dirs
        }
        candidate_dirs: set[Path] = set()
        for path in self.touched_paths:
            for parent in path.parents:
                if not parent.exists():
                    continue
                if _is_allowed_snapshot_path(self.environment, parent):
                    candidate_dirs.add(parent)
        for directory in sorted(
            candidate_dirs,
            key=lambda item: len(item.parts),
            reverse=True,
        ):
            if str(directory.resolve()).casefold() in existing:
                continue
            try:
                directory.rmdir()
            except OSError:
                pass
        return tuple(errors)


def _snapshot_paths(
    plan: ExperienceMigrationPlan,
    target_specs: dict[str, TargetPackageSpec],
) -> tuple[Path, ...]:
    environment = plan.environment
    ledger = plan.initial_ledger
    game_dir = environment.path("game_dir")
    runtime_dir = environment.path("runtime_dir")
    paths: set[Path] = {
        _ledger_path(environment),
        environment.config_path,
        runtime_dir / "activation" / "convergence-managed.activation.json",
        game_dir / RUNTIME_ACTIVATION_PATH,
    }
    generated_profile_name = (
        ledger.get("generated_profile", {}).get("file_name")
        if isinstance(ledger.get("generated_profile"), dict)
        else None
    )
    if isinstance(generated_profile_name, str) and generated_profile_name:
        profile_path = environment.path("generated_profiles_dir") / generated_profile_name
        paths.add(profile_path)
        paths.add(
            runtime_dir
            / "activation"
            / f"{profile_path.stem}.activation.json"
        )

    for pack in ledger.get("packs", []):
        if not isinstance(pack, dict) or not isinstance(pack.get("id"), str):
            continue
        pack_id = pack["id"]
        for relative_path in _pack_file_paths(pack):
            if not _safe_relative_path(relative_path):
                continue
            paths.add(game_dir / relative_path)
            paths.add(runtime_dir / "disabled-packs" / pack_id / relative_path)

    for target_pack_id, spec in target_specs.items():
        for relative_path in spec.package.file_paths:
            if not _safe_relative_path(relative_path):
                raise ExperienceMigrationError(
                    f"目标包文件路径不安全：{target_pack_id}:{relative_path}"
                )
            paths.add(game_dir / relative_path)
            paths.add(
                runtime_dir
                / "disabled-packs"
                / target_pack_id
                / relative_path
            )
    return tuple(paths)


def _ledger_pack_file_checks(
    environment: EnvironmentSnapshot,
    ledger: dict[str, Any],
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    game_dir = environment.path("game_dir")
    runtime_dir = environment.path("runtime_dir")
    for pack in ledger.get("packs", []):
        if not isinstance(pack, dict):
            continue
        pack_id = str(pack["id"])
        enabled = _pack_enabled(pack)
        root = game_dir if enabled else runtime_dir / "disabled-packs" / pack_id
        for item in pack.get("files", []):
            if not isinstance(item, dict):
                continue
            relative_path = str(item["path"])
            location = root / relative_path
            exists = location.is_file()
            size_match = exists and location.stat().st_size == item.get("size")
            sha_match = exists and file_sha256(location) == item.get("sha256")
            checks.append(
                {
                    "pack_id": pack_id,
                    "path": relative_path,
                    "enabled": enabled,
                    "location": str(location),
                    "exists": exists,
                    "size_match": size_match,
                    "sha256_match": sha_match,
                }
            )
    return checks


def _validate_migrated_state(
    plan: ExperienceMigrationPlan,
) -> dict[str, Any]:
    environment = plan.environment
    ledger = load_pack_ledger(environment)
    if not ledger:
        raise ExperienceMigrationError("迁移后安装账本不存在")
    ledger_errors = validate_data(ledger, ProtocolKind.INSTALL_LEDGER)
    if ledger_errors:
        raise ExperienceMigrationError(
            "迁移后安装账本无效：" + "；".join(ledger_errors[:4])
        )
    registry = build_plugin_registry(environment, ledger)
    if registry.error_count:
        messages = [
            f"{plugin.pack_id}: {diagnostic.message}"
            for plugin in registry.plugins
            for diagnostic in plugin.diagnostics
            if diagnostic.severity == "error"
        ]
        raise ExperienceMigrationError(
            "迁移后插件注册表存在错误：" + "；".join(messages[:6])
        )

    ledger_packs = _pack_map(ledger)
    index_by_id = plan.index.by_id()
    verified_packages: list[dict[str, Any]] = []
    for pack_id in plan.verify_target_ids:
        package = index_by_id[pack_id]
        record = ledger_packs.get(pack_id)
        if record is None:
            raise ExperienceMigrationError(f"迁移后缺少目标包：{pack_id}")
        source = record.get("source")
        if (
            record.get("version") != package.version
            or not isinstance(source, dict)
            or source.get("sha256") != package.sha256
        ):
            raise ExperienceMigrationError(f"迁移后目标包版本或来源哈希不一致：{pack_id}")
        verified_packages.append(
            {
                "pack_id": pack_id,
                "version": package.version,
                "sha256": package.sha256,
                "enabled": _pack_enabled(record),
            }
        )

    file_checks = _ledger_pack_file_checks(environment, ledger)
    relevant_file_checks = [
        check
        for check in file_checks
        if check["pack_id"] in set(plan.verify_target_ids)
        or check["pack_id"] in {OLD_CAMEO_PACK_ID, OLD_ATTRACTION_PACK_ID}
    ]
    bad_files = [
        check
        for check in relevant_file_checks
        if not (
            check["exists"]
            and check["size_match"]
            and check["sha256_match"]
        )
    ]
    if bad_files:
        raise ExperienceMigrationError(
            f"迁移后受管文件哈希不一致：{len(bad_files)} 个，首个为 "
            f"{bad_files[0]['pack_id']}:{bad_files[0]['path']}"
        )

    cameo = ledger_packs.get(OLD_CAMEO_PACK_ID)
    if cameo is not None:
        if _pack_enabled(cameo):
            raise ExperienceMigrationError("旧 better-exp-cameo-intel 仍处于启用状态")
        disabled_cameo = (
            environment.path("runtime_dir")
            / "disabled-packs"
            / OLD_CAMEO_PACK_ID
        )
        if not disabled_cameo.is_dir():
            raise ExperienceMigrationError("旧 better-exp-cameo-intel 停用区缺失")

    if OLD_ATTRACTION_PACK_ID in ledger_packs:
        raise ExperienceMigrationError("旧 better-exp-spirit-ash-attraction 仍在安装账本中")
    attraction_disabled = (
        environment.path("runtime_dir")
        / "disabled-packs"
        / OLD_ATTRACTION_PACK_ID
    )
    if attraction_disabled.exists():
        raise ExperienceMigrationError("旧 better-exp-spirit-ash-attraction 停用区仍有残留")

    core = ledger_packs.get(CORE_PACK_ID)
    if core is not None:
        package_paths = {
            str(item.get("path"))
            for item in core.get("packages", [])
            if isinstance(item, dict)
        }
        core_package = plan.index.by_id().get(CORE_PACK_ID)
        core_handles_cameo = core_package is not None and any(
            path.casefold() == "mod/cameo_intel"
            or path.casefold().startswith("mod/cameo_intel/")
            for path in core_package.file_paths
        )
        cameo_requires_core_ownership = (
            OLD_CAMEO_PACK_ID in _pack_map(plan.initial_ledger)
            or core_handles_cameo
        )
        if cameo_requires_core_ownership and "mod/cameo_intel" not in package_paths:
            raise ExperienceMigrationError(
                "Core 未声明 mod/cameo_intel 共享资源包所有权"
            )

    profile_path, profile_sha256 = rebuild_managed_profile(environment)
    ledger = load_pack_ledger(environment)
    if not ledger:
        raise ExperienceMigrationError("重建 profile 后安装账本丢失")
    generated = ledger.get("generated_profile")
    if (
        not isinstance(generated, dict)
        or generated.get("sha256") != profile_sha256
        or not profile_path.is_file()
        or file_sha256(profile_path) != profile_sha256
    ):
        raise ExperienceMigrationError("重建后的 managed profile 哈希不一致")
    activation_path = (
        environment.path("runtime_dir")
        / "activation"
        / f"{profile_path.stem}.activation.json"
    )
    activation_errors = validate_data(
        load_document(activation_path),
        ProtocolKind.ACTIVATION_SNAPSHOT,
    )
    if activation_errors:
        raise ExperienceMigrationError(
            "迁移后激活快照无效：" + "；".join(activation_errors[:4])
        )
    final_registry = build_plugin_registry(environment, ledger)
    if final_registry.error_count:
        raise ExperienceMigrationError(
            f"迁移后插件注册表仍有 {final_registry.error_count} 个错误"
        )
    return {
        "ledger_sha256": file_sha256(_ledger_path(environment)),
        "profile_path": str(profile_path),
        "profile_sha256": profile_sha256,
        "activation_path": str(activation_path),
        "plugin_count": final_registry.plugin_count,
        "legacy_count": final_registry.legacy_count,
        "plugin_error_count": final_registry.error_count,
        "verified_packages": verified_packages,
        "checked_file_count": len(relevant_file_checks),
    }


def _report_base(
    plan: ExperienceMigrationPlan,
    *,
    applied: bool,
) -> dict[str, Any]:
    return plan.to_dict() | {
        "applied": applied,
        "status": "already-migrated" if plan.already_migrated else (
            "applied" if applied else "planned"
        ),
        "generated_at": _utc_now(),
    }


def _write_report(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.tmp")
    temp_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(temp_path, path)


def migrate_experience(
    environment: EnvironmentSnapshot,
    package_index_path: Path,
    *,
    packs: Iterable[str] = (),
    initial_ledger: dict[str, Any] | None = None,
    allow_new_packages: bool = False,
    apply: bool = False,
    process_checker: Callable[[], tuple[str, ...]] = running_game_processes,
) -> ExperienceMigrationResult:
    index = load_experience_package_index(package_index_path)
    plan = build_experience_migration_plan(
        environment,
        index,
        packs=packs,
        initial_ledger=initial_ledger,
        allow_new_packages=allow_new_packages,
    )
    if not apply or plan.already_migrated:
        report = _report_base(plan, applied=False)
        return ExperienceMigrationResult(
            applied=False,
            already_migrated=plan.already_migrated,
            report=report,
            report_path=None,
            snapshot_dir=None,
        )

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = (
        environment.path("runtime_dir")
        / "migrations"
        / f"{timestamp}-{uuid.uuid4().hex[:8]}"
    )
    report = _report_base(plan, applied=True)
    report["started_at"] = _utc_now()
    snapshot: _MigrationSnapshot | None = None
    try:
        blocking = process_checker()
        if blocking:
            raise ExperienceMigrationError(
                f"检测到运行中的进程，拒绝迁移：{', '.join(blocking)}"
            )

        index_by_id = index.by_id()
        target_specs: dict[str, TargetPackageSpec] = {}
        for pack_id in plan.verify_target_ids:
            package = index_by_id.get(pack_id)
            if package is None:
                continue
            target_specs[pack_id] = _archive_target_spec(package)
        for action in plan.package_actions:
            target_specs[action.package_id] = _archive_target_spec(
                index_by_id[action.package_id]
            )
        snapshot = _MigrationSnapshot.create(
            environment,
            run_dir,
            _snapshot_paths(plan, target_specs),
        )
        report["snapshot_dir"] = str(snapshot.snapshot_dir)

        if plan.disable_cameo:
            set_pack_enabled(
                environment,
                OLD_CAMEO_PACK_ID,
                False,
                process_checker=process_checker,
            )
        if plan.disable_attraction:
            set_pack_enabled(
                environment,
                OLD_ATTRACTION_PACK_ID,
                False,
                process_checker=process_checker,
            )

        core_actions = [
            action
            for action in plan.package_actions
            if action.package_id == CORE_PACK_ID
        ]
        other_actions = [
            action
            for action in plan.package_actions
            if action.package_id != CORE_PACK_ID
        ]
        for action in (*core_actions, *other_actions):
            install_pack(
                environment,
                action.source,
                pack_id=action.package_id,
                name=index_by_id[action.package_id].name,
                version=action.version,
                base_profile=str(plan.initial_ledger["base_profile"]),
                replace=action.replace,
                process_checker=process_checker,
            )

        for pack_id in plan.disable_targets_after:
            set_pack_enabled(
                environment,
                pack_id,
                False,
                process_checker=process_checker,
            )

        for migration in plan.config_migrations:
            current_document = read_pack_text_file(
                environment,
                migration.target_pack_id,
                migration.target_path,
            )
            if _normalize_text(current_document.text) == migration.desired_text:
                continue
            save_pack_text_file(
                environment,
                migration.target_pack_id,
                migration.target_path,
                migration.desired_text,
                process_checker=process_checker,
            )

        if plan.remove_attraction:
            current_ledger = load_pack_ledger(environment)
            if current_ledger and OLD_ATTRACTION_PACK_ID in _pack_map(current_ledger):
                delete_disabled_pack(
                    environment,
                    OLD_ATTRACTION_PACK_ID,
                    process_checker=process_checker,
                )

        validation = _validate_migrated_state(plan)
        report["validation"] = validation
        report["finished_at"] = _utc_now()
        report["report_path"] = str(run_dir / "report.json")
        _write_report(run_dir / "report.json", report)
        cache = _artifact_cache(environment)
        cache.flush()
        assert snapshot is not None
        return ExperienceMigrationResult(
            applied=True,
            already_migrated=False,
            report=report,
            report_path=run_dir / "report.json",
            snapshot_dir=snapshot.snapshot_dir,
        )
    except Exception as exc:
        rollback_errors = snapshot.restore() if snapshot is not None else ()
        try:
            cache = _artifact_cache(environment)
            cache.clear()
            cache.flush()
        except (OSError, ValueError, RuntimeError) as cache_exc:
            rollback_errors = (*rollback_errors, f"artifact cache: {cache_exc}")
        failure_report = report | {
            "status": "failed",
            "finished_at": _utc_now(),
            "error": str(exc),
            "rollback_errors": list(rollback_errors),
            "report_path": str(run_dir / "report.json"),
        }
        try:
            _write_report(run_dir / "report.json", failure_report)
        except OSError as report_exc:
            rollback_errors = (
                *rollback_errors,
                f"failure report: {report_exc}",
            )
        if rollback_errors:
            detail = "；".join(rollback_errors[:5])
            raise ExperienceMigrationError(
                f"{exc}；迁移回滚存在错误：{detail}"
            ) from exc
        raise ExperienceMigrationError(str(exc)) from exc


def _artifact_cache(environment: EnvironmentSnapshot) -> Any:
    from er_mod_manager.services.cache import artifact_cache_for

    return artifact_cache_for(environment)
