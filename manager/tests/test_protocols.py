from __future__ import annotations

import copy
from pathlib import Path

import pytest

from er_mod_manager.protocols import (
    ProtocolKind,
    detect_kind,
    load_document,
    validate_data,
    validate_file,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


VALID_FILES = [
    ("examples/mod.toml", ProtocolKind.MOD),
    ("examples/profile.toml", ProtocolKind.DESIRED),
    ("examples/profile-lock.json", ProtocolKind.LOCK),
    ("examples/save-snapshot.json", ProtocolKind.SNAPSHOT),
    ("config/manager.example.toml", ProtocolKind.SETTINGS),
]


@pytest.mark.parametrize(("relative_path", "expected_kind"), VALID_FILES)
def test_examples_are_valid(relative_path: str, expected_kind: ProtocolKind) -> None:
    path = PROJECT_ROOT / relative_path
    result = validate_file(path)
    assert result.kind is expected_kind
    assert result.ok, "\n".join(result.errors)


def test_rejects_path_escaping_mod_root() -> None:
    data = load_document(PROJECT_ROOT / "examples" / "mod.toml")
    data["natives"][0]["path"] = "../outside.dll"
    errors = validate_data(data, ProtocolKind.MOD)
    assert any("相对路径" in error for error in errors)


def test_rejects_duplicate_mod_order() -> None:
    data = load_document(PROJECT_ROOT / "examples" / "profile.toml")
    duplicate = copy.deepcopy(data["mods"][0])
    duplicate["id"] = "another-mod"
    data["mods"].append(duplicate)
    errors = validate_data(data, ProtocolKind.DESIRED)
    assert any("mods[].order" in error for error in errors)


def test_rejects_wrong_snapshot_total() -> None:
    data = load_document(PROJECT_ROOT / "examples" / "save-snapshot.json")
    data["total_bytes"] = 999
    errors = validate_data(data, ProtocolKind.SNAPSHOT)
    assert any("total_bytes" in error for error in errors)


def test_requires_offline_only() -> None:
    data = load_document(PROJECT_ROOT / "config" / "manager.example.toml")
    data["launch"]["offline_only"] = False
    errors = validate_data(data, ProtocolKind.SETTINGS)
    assert any("False" in error or "True" in error for error in errors)


def test_rejects_backup_inside_game_directory() -> None:
    data = load_document(PROJECT_ROOT / "config" / "manager.example.toml")
    data["paths"]["save_backup_dir"] = f"{data['paths']['game_dir']}/backups"
    errors = validate_data(data, ProtocolKind.SETTINGS)
    assert any("不能放在 game_dir 内" in error for error in errors)


def test_rejects_backup_containing_save_source() -> None:
    data = load_document(PROJECT_ROOT / "config" / "manager.example.toml")
    data["paths"]["save_backup_dir"] = "C:/Users/YourName/AppData/Roaming/EldenRing"
    errors = validate_data(data, ProtocolKind.SETTINGS)
    assert any("不能互相包含" in error for error in errors)


def _plugin_manifest(*, activation_kind: str = "core") -> dict[str, object]:
    data: dict[str, object] = {
        "kind": "plugin-manifest",
        "schema_version": 2,
        "id": "better-exp-boss-reinforcements",
        "name": "更坏的体验：首领动态增援",
        "version": "1.2.17",
        "description": "管理器可识别的首领增援插件清单。",
        "activation": (
            {"kind": "core", "id": "boss-reinforcements"}
            if activation_kind == "core"
            else {
                "kind": "module",
                "id": "spirit-ash-attraction",
                "requires_core": "boss-reinforcements",
            }
        ),
        "config_files": [
            {
                "id": "boss-reinforcements",
                "name": "Boss 增援设置",
                "path": "dll/BetterExperience.BossReinforcements.ini",
                "format": "ini-key-value",
                "schema_path": "plugin-config.schema.json",
                "required": True,
            }
        ],
    }
    if activation_kind == "core":
        data["runtime"] = {
            "path": "dll/BetterExperience.BossReinforcements.dll",
            "optional": False,
        }
    return data


def _plugin_config() -> dict[str, object]:
    return {
        "kind": "plugin-config-schema",
        "schema_version": 2,
        "plugin_id": "better-exp-boss-reinforcements",
        "format": "ini-key-value",
        "groups": [
            {
                "id": "core-settings",
                "label": "增援设置",
                "fields": [
                    {
                        "section": "BetterExperience.BossReinforcements",
                        "key": "MaxFieldUnits",
                        "kind": "int",
                        "label": "场上单位权重上限 G",
                        "help": "标准难度为 6。",
                        "default": 6,
                        "minimum": 1,
                        "maximum": 30,
                        "step": 1,
                        "use_slider": True,
                        "effective": "next-encounter",
                    }
                ],
            }
        ],
        "dynamic_rules": [
            {
                "id": "cameo-quotes",
                "section_prefix": "CameoQuote.",
                "key_prefix": "CameoQuote.",
                "spec": {
                    "kind": "text",
                    "label": "残影专属台词",
                    "help": "按 Boss 名称关键词匹配。",
                },
                "label_template": "残影台词 · {key}",
            }
        ],
    }


@pytest.mark.parametrize("activation_kind", ["core", "module"])
def test_plugin_manifest_v2_is_detected_and_valid(activation_kind: str) -> None:
    data = _plugin_manifest(activation_kind=activation_kind)
    path = PROJECT_ROOT / "plugin.json"
    assert detect_kind(path, data) is ProtocolKind.PLUGIN_MANIFEST
    assert validate_data(data, ProtocolKind.PLUGIN_MANIFEST) == []


def test_plugin_config_v2_is_detected_and_valid() -> None:
    data = _plugin_config()
    path = PROJECT_ROOT / "plugin-config.schema.json"
    assert detect_kind(path, data) is ProtocolKind.PLUGIN_CONFIG
    assert validate_data(data, ProtocolKind.PLUGIN_CONFIG) == []


def test_plugin_manifest_rejects_duplicate_paths_and_invalid_activation() -> None:
    data = _plugin_manifest()
    data["activation"] = {"kind": "module", "id": "no-core"}
    duplicate = copy.deepcopy(data["config_files"][0])
    duplicate["id"] = "second-config"
    data["config_files"].append(duplicate)
    errors = validate_data(data, ProtocolKind.PLUGIN_MANIFEST)
    assert any("requires_core" in error for error in errors)
    assert any("config_files[*].path" in error for error in errors)
    assert any("config_files[*].schema_path" in error for error in errors)


def test_plugin_config_rejects_duplicate_fields_ranges_and_ambiguous_rules() -> None:
    data = _plugin_config()
    field = copy.deepcopy(data["groups"][0]["fields"][0])
    field["minimum"] = 40
    field["maximum"] = 30
    field["default"] = 50
    data["groups"][0]["fields"].append(field)
    data["dynamic_rules"][0]["key"] = "CameoQuote.Exact"
    data["dynamic_rules"][0]["key_prefix"] = "CameoQuote."
    errors = validate_data(data, ProtocolKind.PLUGIN_CONFIG)
    assert any("重复字段" in error for error in errors)
    assert any("minimum 不能大于 maximum" in error for error in errors)
    assert any("默认值不能大于 maximum" in error for error in errors)
    assert any("必须且只能声明 key 或 key_prefix" in error for error in errors)


def test_plugin_manifest_requires_runtime_for_core_and_dll_path() -> None:
    data = _plugin_manifest()
    data["runtime"]["path"] = "dll/BetterExperience.BossReinforcements.ini"
    errors = validate_data(data, ProtocolKind.PLUGIN_MANIFEST)
    assert any("必须是 DLL" in error for error in errors)
    del data["runtime"]
    errors = validate_data(data, ProtocolKind.PLUGIN_MANIFEST)
    assert any("必须声明运行时 DLL" in error for error in errors)
