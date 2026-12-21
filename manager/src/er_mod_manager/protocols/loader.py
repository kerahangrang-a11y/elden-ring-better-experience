from __future__ import annotations

import json
import tomllib
from collections import Counter
from dataclasses import dataclass
from enum import Enum
from functools import cache
from pathlib import Path, PureWindowsPath
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from er_mod_manager.paths import SCHEMAS_DIR


class ProtocolKind(str, Enum):
    MOD = "mod"
    DESIRED = "desired"
    LOCK = "lock"
    SNAPSHOT = "snapshot"
    SETTINGS = "settings"
    INSTALL_LEDGER = "installed-packs"
    PLUGIN_MANIFEST = "plugin-manifest"
    PLUGIN_CONFIG = "plugin-config"
    ACTIVATION_SNAPSHOT = "plugin-activation-snapshot"


SCHEMA_BY_KIND = {
    ProtocolKind.MOD: "mod-manifest.schema.json",
    ProtocolKind.DESIRED: "desired-state.schema.json",
    ProtocolKind.LOCK: "profile-lock.schema.json",
    ProtocolKind.SNAPSHOT: "save-snapshot.schema.json",
    ProtocolKind.SETTINGS: "manager-settings.schema.json",
    ProtocolKind.INSTALL_LEDGER: "installed-packs.schema.json",
    ProtocolKind.PLUGIN_MANIFEST: "plugin-manifest.schema.json",
    ProtocolKind.PLUGIN_CONFIG: "plugin-config.schema.json",
    ProtocolKind.ACTIVATION_SNAPSHOT: "plugin-activation-snapshot.schema.json",
}

FORMAT_CHECKER = FormatChecker()


class ProtocolError(ValueError):
    """Raised when a protocol file cannot be read, parsed, or classified."""


@dataclass(frozen=True)
class ValidationResult:
    path: Path
    kind: ProtocolKind
    errors: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.errors


def load_document(path: Path) -> dict[str, Any]:
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8-sig")
        if path.suffix.lower() == ".toml":
            data = tomllib.loads(raw)
        elif path.suffix.lower() == ".json":
            data = json.loads(raw)
        else:
            raise ProtocolError(
                f"不支持的协议文件扩展名：{path.suffix or '(无)'}，只支持 .toml 和 .json"
            )
    except ProtocolError:
        raise
    except (OSError, UnicodeError, tomllib.TOMLDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"无法读取或解析协议文件 {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ProtocolError(f"协议文件顶层必须是对象/表：{path}")
    return data


def detect_kind(path: Path, data: dict[str, Any]) -> ProtocolKind:
    if data.get("kind") == "plugin-manifest":
        return ProtocolKind.PLUGIN_MANIFEST
    if data.get("kind") == "plugin-config-schema":
        return ProtocolKind.PLUGIN_CONFIG
    if data.get("kind") == "plugin-activation-snapshot":
        return ProtocolKind.ACTIVATION_SNAPSHOT
    if "paths" in data and "launch" in data:
        return ProtocolKind.SETTINGS
    if "mod" in data and "profile_id" not in data:
        return ProtocolKind.MOD
    if "profile_id" in data and "mods" in data:
        return ProtocolKind.DESIRED
    if "snapshot_id" in data:
        return ProtocolKind.SNAPSHOT
    if "resolved_mods" in data and "generated_profile" in data:
        if "packs" in data:
            return ProtocolKind.INSTALL_LEDGER
        return ProtocolKind.LOCK
    if "packs" in data and "base_profile" in data:
        return ProtocolKind.INSTALL_LEDGER
    raise ProtocolError(f"无法根据内容判断协议类型：{path}。请使用 --kind 明确指定。")


@cache
def _load_schema_file(file_name: str) -> dict[str, Any]:
    path = SCHEMAS_DIR / file_name
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"无法读取协议定义 {path}: {exc}") from exc


def schema_for(kind: ProtocolKind) -> dict[str, Any]:
    return _load_schema_file(SCHEMA_BY_KIND[kind])


def _format_location(parts: Any) -> str:
    location = "$"
    for part in parts:
        if isinstance(part, int):
            location += f"[{part}]"
        else:
            location += f".{part}"
    return location


def validate_file(path: Path, kind: ProtocolKind | None = None) -> ValidationResult:
    path = Path(path)
    data = load_document(path)
    resolved_kind = kind or detect_kind(path, data)
    errors = validate_data(data, resolved_kind)
    return ValidationResult(path=path, kind=resolved_kind, errors=tuple(errors))


def validate_data(data: dict[str, Any], kind: ProtocolKind) -> list[str]:
    schema = schema_for(kind)
    validator = Draft202012Validator(schema, format_checker=FORMAT_CHECKER)
    errors = [
        f"{_format_location(error.absolute_path)}: {error.message}"
        for error in sorted(validator.iter_errors(data), key=lambda item: list(item.absolute_path))
    ]
    errors.extend(_semantic_errors(data, kind))
    return errors


def _semantic_errors(data: dict[str, Any], kind: ProtocolKind) -> list[str]:
    if kind is ProtocolKind.MOD:
        return _validate_mod_manifest(data)
    if kind is ProtocolKind.DESIRED:
        return _validate_desired_state(data)
    if kind is ProtocolKind.LOCK:
        return _validate_profile_lock(data)
    if kind is ProtocolKind.SNAPSHOT:
        return _validate_save_snapshot(data)
    if kind is ProtocolKind.SETTINGS:
        return _validate_settings(data)
    if kind is ProtocolKind.INSTALL_LEDGER:
        return _validate_install_ledger(data)
    if kind is ProtocolKind.PLUGIN_MANIFEST:
        return _validate_plugin_manifest(data)
    if kind is ProtocolKind.PLUGIN_CONFIG:
        return _validate_plugin_config(data)
    if kind is ProtocolKind.ACTIVATION_SNAPSHOT:
        return _validate_activation_snapshot(data)
    return []


def _validate_plugin_manifest(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    activation = data.get("activation", {})
    runtime = data.get("runtime")
    activation_kind = activation.get("kind")
    if activation_kind == "core" and runtime is None:
        errors.append("$.runtime: core 插件必须声明运行时 DLL")
    if activation_kind == "core" and isinstance(activation.get("requires_core"), str):
        errors.append("$.activation.requires_core: core 插件不能依赖另一个 core")
    if activation_kind == "module" and not isinstance(activation.get("requires_core"), str):
        errors.append("$.activation.requires_core: module 插件必须声明所属 core")
    if runtime is not None:
        runtime_path = runtime.get("path")
        if isinstance(runtime_path, str) and Path(runtime_path).suffix.casefold() != ".dll":
            errors.append("$.runtime.path: 运行时必须是 DLL")
        if not _is_safe_relative_path(runtime_path):
            errors.append("$.runtime.path: 必须是不含 ..、反斜杠或盘符的相对路径")
    config_ids = [item.get("id") for item in data.get("config_files", []) if isinstance(item, dict)]
    _check_unique(errors, "$.config_files[*].id", config_ids)
    config_paths = [
        item.get("path") for item in data.get("config_files", []) if isinstance(item, dict)
    ]
    _check_unique(errors, "$.config_files[*].path", config_paths)
    for relative_path in config_paths:
        if not _is_safe_relative_path(relative_path):
            errors.append("$.config_files[*].path: 必须是不含 ..、反斜杠或盘符的相对路径")
    schema_paths = [
        item.get("schema_path")
        for item in data.get("config_files", [])
        if isinstance(item, dict)
    ]
    _check_unique(errors, "$.config_files[*].schema_path", schema_paths)
    for relative_path in schema_paths:
        if not _is_safe_relative_path(relative_path):
            errors.append(
                "$.config_files[*].schema_path: 必须是不含 ..、反斜杠或盘符的相对路径"
            )
    dependency_ids = [
        item.get("id") for item in data.get("dependencies", []) if isinstance(item, dict)
    ]
    _check_unique(errors, "$.dependencies[*].id", dependency_ids)
    if data.get("id") in dependency_ids:
        errors.append("$.dependencies: 插件不能依赖自己")
    return errors


def _validate_plugin_config(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    group_ids = [item.get("id") for item in data.get("groups", []) if isinstance(item, dict)]
    _check_unique(errors, "$.groups[*].id", group_ids)
    fields: list[tuple[str, str]] = []
    for group in data.get("groups", []):
        if not isinstance(group, dict):
            continue
        for field in group.get("fields", []):
            if not isinstance(field, dict):
                continue
            section = field.get("section")
            key = field.get("key")
            if isinstance(section, str) and isinstance(key, str):
                fields.append((section.casefold(), key.casefold()))
            minimum = field.get("minimum")
            maximum = field.get("maximum")
            if (
                isinstance(minimum, (int, float))
                and isinstance(maximum, (int, float))
                and minimum > maximum
            ):
                errors.append("$.groups[*].fields: minimum 不能大于 maximum")
            if field.get("kind") == "choice" and not field.get("choices"):
                errors.append("$.groups[*].fields: choice 字段必须声明 choices")
            errors.extend(_validate_field_default_and_choices("$.groups[*].fields", field))
    counts = Counter(fields)
    for (section, key), count in counts.items():
        if count > 1:
            errors.append(f"$.groups[*].fields: 重复字段 {section}/{key}")
    dynamic_ids = [
        item.get("id") for item in data.get("dynamic_rules", []) if isinstance(item, dict)
    ]
    _check_unique(errors, "$.dynamic_rules[*].id", dynamic_ids)
    for rule in data.get("dynamic_rules", []):
        if not isinstance(rule, dict):
            continue
        has_key = isinstance(rule.get("key"), str)
        has_prefix = isinstance(rule.get("key_prefix"), str)
        if has_key == has_prefix:
            errors.append("$.dynamic_rules: 每条规则必须且只能声明 key 或 key_prefix")
        spec = rule.get("spec")
        if isinstance(spec, dict):
            minimum = spec.get("minimum")
            maximum = spec.get("maximum")
            if (
                isinstance(minimum, (int, float))
                and isinstance(maximum, (int, float))
                and minimum > maximum
            ):
                errors.append("$.dynamic_rules[*].spec: minimum 不能大于 maximum")
            errors.extend(
                _validate_field_default_and_choices("$.dynamic_rules[*].spec", spec)
            )
    return errors


def _validate_activation_snapshot(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    plugins = [item for item in data.get("plugins", []) if isinstance(item, dict)]
    modules = [
        item for item in data.get("activation_modules", []) if isinstance(item, dict)
    ]
    _check_unique(errors, "$.plugins[*].pack_id", [item.get("pack_id") for item in plugins])
    _check_unique(
        errors,
        "$.activation_modules[*].pack_id",
        [item.get("pack_id") for item in modules],
    )

    plugin_by_pack = {
        item.get("pack_id"): item
        for item in plugins
        if isinstance(item.get("pack_id"), str)
    }
    core_state: dict[str, list[bool]] = {}
    for module in modules:
        if module.get("activation_kind") == "core":
            activation_id = module.get("activation_id")
            if isinstance(activation_id, str):
                core_state.setdefault(activation_id, []).append(
                    module.get("active") is True
                )
            if module.get("requires_core") is not None:
                errors.append(
                    "$.activation_modules: core 激活项不能声明 requires_core"
                )
        elif module.get("activation_kind") == "module" and not isinstance(
            module.get("requires_core"), str
        ):
            errors.append("$.activation_modules: module 激活项必须声明 requires_core")

    for module in modules:
        if module.get("active") is not True:
            continue
        plugin = plugin_by_pack.get(module.get("pack_id"))
        if plugin is None:
            errors.append(
                f"$.activation_modules: {module.get('pack_id')} 没有对应的插件记录"
            )
            continue
        if plugin.get("effective_enabled") is not True:
            errors.append(
                f"$.activation_modules: {module.get('pack_id')} 的 active 与插件生效状态不一致"
            )
        if module.get("activation_kind") == "module":
            cores = core_state.get(str(module.get("requires_core")), [])
            if cores != [True]:
                errors.append(
                    f"$.activation_modules: module {module.get('activation_id')} "
                    "在 core 不存在、停用或重复时不能处于 active"
                )

    for plugin in plugins:
        pack_id = plugin.get("pack_id")
        if plugin.get("status") == "invalid" and plugin.get("effective_enabled") is True:
            errors.append(f"$.plugins: 无效插件 {pack_id} 必须 fail-closed")
        if plugin.get("status") == "legacy" and plugin.get("activation_kind") != "legacy":
            errors.append(f"$.plugins: legacy 插件 {pack_id} 的 activation_kind 必须为 legacy")

    summary = data.get("summary", {})
    if isinstance(summary, dict):
        expected = {
            "total_packs": len(plugins),
            "plugin_count": sum(1 for item in plugins if item.get("status") != "legacy"),
            "legacy_count": sum(1 for item in plugins if item.get("status") == "legacy"),
            "plugin_error_count": sum(
                1
                for item in plugins
                if any(
                    isinstance(diagnostic, dict)
                    and diagnostic.get("severity") == "error"
                    for diagnostic in item.get("diagnostics", [])
                )
            ),
            "effective_enabled_count": sum(
                1 for item in plugins if item.get("effective_enabled") is True
            ),
            "module_disabled_count": sum(
                1
                for item in plugins
                if item.get("activation_kind") == "module"
                and item.get("effective_enabled") is not True
            ),
        }
        for key, value in expected.items():
            if summary.get(key) != value:
                errors.append(f"$.summary.{key}: 应为 {value}，实际为 {summary.get(key)}")
    return errors


def _validate_field_default_and_choices(location: str, field: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    kind = field.get("kind")
    default = field.get("default")
    minimum = field.get("minimum")
    maximum = field.get("maximum")
    if isinstance(default, (int, float)) and not isinstance(default, bool):
        if isinstance(minimum, (int, float)) and default < minimum:
            errors.append(f"{location}.default: 默认值不能小于 minimum")
        if isinstance(maximum, (int, float)) and default > maximum:
            errors.append(f"{location}.default: 默认值不能大于 maximum")
    expected_types = {
        "bool": bool,
        "int": int,
        "float": (int, float),
        "text": str,
        "choice": str,
    }
    expected = expected_types.get(kind)
    if default is not None and expected is not None:
        valid_default = isinstance(default, expected) and not (
            kind in {"int", "float"} and isinstance(default, bool)
        )
        if not valid_default:
            errors.append(f"{location}.default: 默认值类型与 kind={kind} 不一致")
    if kind == "choice" and isinstance(default, str):
        choices = field.get("choices", [])
        allowed = {
            choice.get("value")
            for choice in choices
            if isinstance(choice, dict) and isinstance(choice.get("value"), str)
        }
        if default not in allowed:
            errors.append(f"{location}.default: 默认值不在 choices 中")
    return errors


def _is_safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value or value != value.strip():
        return False
    if "\\" in value or value.startswith("/") or ":" in value:
        return False
    return all(part not in ("", ".", "..") for part in value.split("/"))


def _is_absolute_windows_path(value: Any) -> bool:
    if not isinstance(value, str) or not value or "\\" in value:
        return False
    pure = PureWindowsPath(value)
    return bool(pure.drive) and pure.is_absolute()


def _is_within(child: PureWindowsPath, parent: PureWindowsPath) -> bool:
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def _duplicate_values(values: list[Any]) -> list[Any]:
    counts = Counter(value for value in values if isinstance(value, (str, int)))
    return [value for value, count in counts.items() if count > 1]


def _check_unique(errors: list[str], label: str, values: list[Any]) -> None:
    duplicates = _duplicate_values(values)
    if duplicates:
        joined = ", ".join(str(value) for value in duplicates)
        errors.append(f"{label} 不能重复：{joined}")


def _validate_mod_manifest(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    packages = data.get("packages", [])
    natives = data.get("natives", [])

    if isinstance(packages, list) and isinstance(natives, list) and not packages and not natives:
        errors.append("mod 清单至少需要一个 [[packages]] 或 [[natives]] 条目")

    package_ids: list[Any] = []
    if isinstance(packages, list):
        for index, item in enumerate(packages):
            if not isinstance(item, dict):
                continue
            package_ids.append(item.get("id"))
            path = item.get("path")
            if isinstance(path, str) and not _is_safe_relative_path(path):
                errors.append(
                    f"packages[{index}].path 必须是安全的相对路径，使用 / 分隔且不能包含 .."
                )

    native_ids: list[Any] = []
    if isinstance(natives, list):
        for index, item in enumerate(natives):
            if not isinstance(item, dict):
                continue
            native_ids.append(item.get("id"))
            path = item.get("path")
            if isinstance(path, str) and not _is_safe_relative_path(path):
                errors.append(
                    f"natives[{index}].path 必须是安全的相对路径，使用 / 分隔且不能包含 .."
                )

    _check_unique(errors, "packages[].id", package_ids)
    _check_unique(errors, "natives[].id", native_ids)
    combined_ids = [value for value in (*package_ids, *native_ids) if isinstance(value, str)]
    _check_unique(errors, "packages[].id 与 natives[].id 合并后", combined_ids)

    mod_section = data.get("mod")
    own_id = mod_section.get("id") if isinstance(mod_section, dict) else None
    dependency_ids: list[Any] = []
    conflict_ids: list[Any] = []

    dependencies = data.get("dependencies", [])
    if isinstance(dependencies, list):
        for index, item in enumerate(dependencies):
            if not isinstance(item, dict):
                continue
            dependency_id = item.get("id")
            dependency_ids.append(dependency_id)
            if own_id and dependency_id == own_id:
                errors.append(f"dependencies[{index}] 不能依赖 mod 自己")

    conflicts = data.get("conflicts", [])
    if isinstance(conflicts, list):
        for index, item in enumerate(conflicts):
            if not isinstance(item, dict):
                continue
            conflict_id = item.get("id")
            conflict_ids.append(conflict_id)
            if own_id and conflict_id == own_id:
                errors.append(f"conflicts[{index}] 不能声明与 mod 自己冲突")

    _check_unique(errors, "dependencies[].id", dependency_ids)
    _check_unique(errors, "conflicts[].id", conflict_ids)

    overlap = sorted(
        {value for value in dependency_ids if isinstance(value, str) and value in set(conflict_ids)}
    )
    if overlap:
        errors.append(f"同一个 mod 不能同时出现在依赖和冲突中：{', '.join(overlap)}")

    return errors


def _validate_desired_state(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    mods = data.get("mods", [])
    if not isinstance(mods, list):
        return errors

    mod_ids = [item.get("id") for item in mods if isinstance(item, dict)]
    orders = [item.get("order") for item in mods if isinstance(item, dict)]
    _check_unique(errors, "mods[].id", mod_ids)
    _check_unique(errors, "mods[].order", orders)
    return errors


def _validate_profile_lock(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    resolved_mods = data.get("resolved_mods", [])
    if not isinstance(resolved_mods, list):
        return errors

    mod_ids: list[Any] = []
    orders: list[Any] = []
    for mod_index, mod in enumerate(resolved_mods):
        if not isinstance(mod, dict):
            continue
        mod_ids.append(mod.get("id"))
        orders.append(mod.get("order"))
        entry_ids: list[Any] = []

        packages = mod.get("packages", [])
        if isinstance(packages, list):
            for index, item in enumerate(packages):
                if not isinstance(item, dict):
                    continue
                entry_ids.append(item.get("id"))
                path = item.get("path")
                if isinstance(path, str) and not _is_safe_relative_path(path):
                    errors.append(
                        f"resolved_mods[{mod_index}].packages[{index}].path 必须是安全的相对路径"
                    )

        natives = mod.get("natives", [])
        if isinstance(natives, list):
            for index, item in enumerate(natives):
                if not isinstance(item, dict):
                    continue
                entry_ids.append(item.get("id"))
                path = item.get("path")
                if isinstance(path, str) and not _is_safe_relative_path(path):
                    errors.append(
                        f"resolved_mods[{mod_index}].natives[{index}].path 必须是安全的相对路径"
                    )

        _check_unique(
            errors,
            f"resolved_mods[{mod_index}] 的 package/native id",
            entry_ids,
        )

    _check_unique(errors, "resolved_mods[].id", mod_ids)
    _check_unique(errors, "resolved_mods[].order", orders)
    return errors


def _validate_save_snapshot(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    files = data.get("files", [])
    if not isinstance(files, list):
        return errors

    paths: list[Any] = []
    sizes: list[int] = []
    sizes_are_valid = True
    for index, item in enumerate(files):
        if not isinstance(item, dict):
            sizes_are_valid = False
            continue
        path = item.get("path")
        paths.append(path)
        if isinstance(path, str) and not _is_safe_relative_path(path):
            errors.append(f"files[{index}].path 必须是安全的相对路径")
        size = item.get("size")
        if isinstance(size, int) and not isinstance(size, bool):
            sizes.append(size)
        else:
            sizes_are_valid = False

    _check_unique(errors, "files[].path", paths)
    total_bytes = data.get("total_bytes")
    if (
        sizes_are_valid
        and isinstance(total_bytes, int)
        and not isinstance(total_bytes, bool)
        and sum(sizes) != total_bytes
    ):
        errors.append(f"total_bytes 应等于所有文件大小之和 {sum(sizes)}，当前为 {total_bytes}")
    return errors


def _validate_settings(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    paths = data.get("paths")
    if not isinstance(paths, dict):
        return errors

    path_keys = (
        "workspace_dir",
        "game_dir",
        "game_exe",
        "me3_exe",
        "me3_profiles_dir",
        "mod_library_dir",
        "runtime_dir",
        "generated_profiles_dir",
        "logs_dir",
        "save_source_dir",
        "save_backup_dir",
    )

    for key in path_keys:
        value = paths.get(key)
        if isinstance(value, str) and not _is_absolute_windows_path(value):
            errors.append(f"paths.{key} 必须是带盘符的 Windows 绝对路径，并使用 / 分隔")

    game_exe = paths.get("game_exe")
    if isinstance(game_exe, str) and PureWindowsPath(game_exe).name.casefold() != "eldenring.exe":
        errors.append("paths.game_exe 必须指向 eldenring.exe")

    me3_exe = paths.get("me3_exe")
    if isinstance(me3_exe, str) and PureWindowsPath(me3_exe).name.casefold() != "me3.exe":
        errors.append("paths.me3_exe 必须指向 me3.exe")

    game_dir = paths.get("game_dir")
    if isinstance(game_dir, str) and _is_absolute_windows_path(game_dir):
        game_path = PureWindowsPath(game_dir)
        for key in (
            "mod_library_dir",
            "runtime_dir",
            "generated_profiles_dir",
            "logs_dir",
            "save_backup_dir",
        ):
            value = paths.get(key)
            if (
                isinstance(value, str)
                and _is_absolute_windows_path(value)
                and _is_within(PureWindowsPath(value), game_path)
            ):
                errors.append(f"paths.{key} 不能放在 game_dir 内，避免误写游戏目录")

    save_source = paths.get("save_source_dir")
    save_backup = paths.get("save_backup_dir")
    if (
        isinstance(save_source, str)
        and isinstance(save_backup, str)
        and _is_absolute_windows_path(save_source)
        and _is_absolute_windows_path(save_backup)
    ):
        source_path = PureWindowsPath(save_source)
        backup_path = PureWindowsPath(save_backup)
        if _is_within(backup_path, source_path) or _is_within(source_path, backup_path):
            errors.append("save_backup_dir 与 save_source_dir 不能互相包含")

    return errors


def _validate_install_ledger(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    packs = data.get("packs", [])
    if not isinstance(packs, list):
        return errors

    pack_ids: list[Any] = []
    native_paths: list[str] = []
    for pack_index, pack in enumerate(packs):
        if not isinstance(pack, dict):
            continue
        pack_ids.append(pack.get("id"))
        files = pack.get("files", [])
        file_paths: list[Any] = []
        if isinstance(files, list):
            for file_index, item in enumerate(files):
                if not isinstance(item, dict):
                    continue
                path = item.get("path")
                file_paths.append(path)
                if isinstance(path, str) and not _is_safe_relative_path(path):
                    errors.append(
                        f"packs[{pack_index}].files[{file_index}].path 必须是安全的相对路径"
                    )
                action = item.get("action")
                if action == "replaced" and not isinstance(item.get("backup"), str):
                    errors.append(
                        f"packs[{pack_index}].files[{file_index}] 覆盖已有文件时必须记录 backup"
                    )
        _check_unique(errors, f"packs[{pack_index}].files[].path", file_paths)

        natives = pack.get("natives", [])
        if isinstance(natives, list):
            for native_index, item in enumerate(natives):
                if not isinstance(item, dict):
                    continue
                path = item.get("path")
                if isinstance(path, str):
                    native_paths.append(path)
                    folded = path.casefold()
                    allowed_native = (
                        (path.startswith("mod/dll/") and folded.endswith(".dll"))
                        or folded == "seamlesscoop/ersc.dll"
                        or folded == "eldenringdlss/reshade64.asi"
                    )
                    if not allowed_native:
                        errors.append(
                            f"packs[{pack_index}].natives[{native_index}].path "
                            "必须位于 mod/dll/、SeamlessCoop/ersc.dll "
                            "或 EldenRingDLSS/ReShade64.asi"
                        )
                    if not _is_safe_relative_path(path):
                        errors.append(
                            f"packs[{pack_index}].natives[{native_index}].path 必须是安全的相对路径"
                        )

    _check_unique(errors, "packs[].id", pack_ids)
    _check_unique(errors, "packs[].natives[].path", native_paths)
    return errors
