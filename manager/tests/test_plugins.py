from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from er_mod_manager.protocols import ProtocolKind, validate_data
from er_mod_manager.services.activations import write_activation_snapshot
from er_mod_manager.services.environment import EnvironmentSnapshot, PathStatus
from er_mod_manager.services.ini_config import parse_ini_entries
from er_mod_manager.services.plugins import build_plugin_registry


def _environment(tmp_path: Path) -> EnvironmentSnapshot:
    game_dir = tmp_path / "Game"
    runtime_dir = tmp_path / "runtime"
    game_dir.mkdir()
    runtime_dir.mkdir()
    return EnvironmentSnapshot(
        config_path=tmp_path / "manager.toml",
        settings={},
        path_statuses=(
            PathStatus("game_dir", "游戏目录", game_dir, True, True),
            PathStatus("runtime_dir", "运行缓存", runtime_dir, False, False),
        ),
        profile_count=0,
        save_file_count=0,
    )


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _schema_document(plugin_id: str) -> dict[str, Any]:
    return {
        "kind": "plugin-config-schema",
        "schema_version": 2,
        "plugin_id": plugin_id,
        "format": "ini-key-value",
        "groups": [
            {
                "id": "combat",
                "label": "战斗",
                "description": "主要战斗参数",
                "fields": [
                    {
                        "section": "TestCore",
                        "key": "Enabled",
                        "kind": "bool",
                        "label": "启用插件",
                        "help": "关闭后停止该插件功能。",
                        "default": True,
                        "effective": "next-launch",
                    },
                    {
                        "section": "TestCore",
                        "key": "RollIntervalSeconds",
                        "kind": "int",
                        "label": "检定间隔",
                        "help": "两次触发检定之间的等待时间。",
                        "minimum": 10,
                        "maximum": 600,
                        "step": 5,
                        "default": 60,
                        "unit": "秒",
                        "effective": "next-launch",
                        "use_slider": True,
                        "difficulty": "数值越低触发越频繁。",
                    },
                ],
            },
            {
                "id": "advanced",
                "label": "高级",
                "fields": [
                    {
                        "section": "TestCore",
                        "key": "LogEnabled",
                        "kind": "bool",
                        "label": "写入日志",
                        "help": "记录诊断信息。",
                        "default": False,
                        "advanced": True,
                    }
                ],
            },
        ],
        "dynamic_rules": [
            {
                "id": "priority-plan",
                "section_prefix": "PriorityPlan.",
                "key": "DamagePercent",
                "group_id": "plans",
                "group_label": "重点方案",
                "group_order": 50,
                "label_template": "{keyword} 伤害倍率",
                "help_template": "调整 {keyword} 的伤害倍率。",
                "spec": {
                    "kind": "int",
                    "label": "伤害倍率",
                    "help": "按方案调整伤害倍率。",
                    "minimum": 50,
                    "maximum": 300,
                    "default": 100,
                    "unit": "%",
                    "effective": "next-encounter",
                },
            }
        ],
    }


def _plugin_pack(
    environment: EnvironmentSnapshot,
    *,
    pack_id: str = "test-core-pack",
    plugin_id: str = "test-core",
    enabled: bool = True,
    activation_kind: str = "core",
    activation_id: str = "test-core-runtime",
    requires_core: str | None = None,
    schema_plugin_id: str | None = None,
    include_schema_in_ledger: bool = True,
) -> dict[str, Any]:
    mod_root = (
        environment.path("game_dir") / "mod"
        if enabled
        else environment.path("runtime_dir") / "disabled-packs" / pack_id / "mod"
    )
    manifest_relative = f"mod/plugins/{plugin_id}/plugin.json"
    config_relative = f"dll/{plugin_id}.ini"
    schema_relative = f"plugins/{plugin_id}/config.schema.json"
    runtime_relative = f"dll/{plugin_id}.dll"
    activation: dict[str, Any] = {"kind": activation_kind, "id": activation_id}
    if requires_core is not None:
        activation["requires_core"] = requires_core
    manifest: dict[str, Any] = {
        "kind": "plugin-manifest",
        "schema_version": 2,
        "id": plugin_id,
        "name": f"{plugin_id} 名称",
        "version": "1.0.0",
        "description": "用于插件服务测试的清单。",
        "activation": activation,
        "config_files": [
            {
                "id": "main",
                "name": "主配置",
                "path": config_relative,
                "format": "ini-key-value",
                "schema_path": schema_relative,
            }
        ],
    }
    if activation_kind == "core":
        manifest["runtime"] = {"path": runtime_relative, "optional": False}
        _write_text(mod_root / runtime_relative, "dll")
    _write_text(mod_root / config_relative, "[TestCore]\nEnabled=true\nRollIntervalSeconds=60\n")
    _write_text(
        mod_root / schema_relative,
        json.dumps(
            _schema_document(schema_plugin_id or plugin_id),
            ensure_ascii=False,
        ),
    )
    _write_text(
        mod_root / manifest_relative.removeprefix("mod/"),
        json.dumps(manifest, ensure_ascii=False),
    )

    files = [
        {"path": manifest_relative},
        {"path": f"mod/{config_relative}"},
    ]
    if include_schema_in_ledger:
        files.append({"path": f"mod/{schema_relative}"})
    if activation_kind == "core":
        files.append({"path": f"mod/{runtime_relative}"})
    return {
        "id": pack_id,
        "name": f"{pack_id} 名称",
        "version": "1.0.0",
        "enabled": enabled,
        "locked": False,
        "source": {"file_name": f"{pack_id}.zip", "sha256": "a" * 64},
        "files": files,
        "natives": [],
    }


def test_plugin_registry_loads_enabled_and_disabled_package_schema(
    tmp_path: Path,
) -> None:
    environment = _environment(tmp_path)
    enabled_pack = _plugin_pack(environment, enabled=True)
    disabled_pack = _plugin_pack(
        environment,
        pack_id="test-disabled-pack",
        plugin_id="test-disabled",
        enabled=False,
        activation_id="test-disabled-runtime",
    )

    registry = build_plugin_registry(
        environment,
        {"packs": [enabled_pack, disabled_pack]},
    )

    enabled = registry.by_pack_id("test-core-pack")
    disabled = registry.by_pack_id("test-disabled-pack")
    assert enabled is not None
    assert disabled is not None
    assert enabled.status == "plugin"
    assert enabled.effective_enabled is True
    assert enabled.manifest_sha256 is not None
    assert len(enabled.manifest_sha256) == 64
    assert enabled.runtime_exists is True
    assert enabled.config_count == 1
    assert enabled.schema_ready is True
    assert enabled.config_files[0].schema is not None
    assert enabled.config_files[0].schema.field_count == 3

    assert disabled.status == "plugin"
    assert disabled.enabled is False
    assert disabled.effective_enabled is False
    assert disabled.schema_ready is True
    assert disabled.runtime_location is not None
    assert "disabled-packs/test-disabled-pack" in disabled.runtime_location.as_posix()


def test_package_schema_matches_static_and_dynamic_fields_with_metadata(
    tmp_path: Path,
) -> None:
    environment = _environment(tmp_path)
    pack = _plugin_pack(environment)
    registry = build_plugin_registry(environment, {"packs": [pack]})
    plugin = registry.by_pack_id("test-core-pack")
    assert plugin is not None
    schema = plugin.config_files[0].schema
    assert schema is not None
    assert schema.dynamic_rule_count == 1

    static_entry = parse_ini_entries("[TestCore]\nRollIntervalSeconds=90\n")[0]
    static_match = schema.match(static_entry)
    assert static_match is not None
    assert static_match.source == "static"
    assert static_match.group_id == "combat"
    assert static_match.spec.label == "检定间隔"
    assert static_match.spec.unit == "秒"
    assert static_match.spec.effective == "next-launch"
    assert static_match.spec.default == 60
    assert static_match.spec.difficulty == "数值越低触发越频繁。"

    dynamic_entry = parse_ini_entries("[PriorityPlan.Malenia]\nDamagePercent=125\n")[0]
    dynamic_match = schema.match(dynamic_entry)
    assert dynamic_match is not None
    assert dynamic_match.source == "dynamic"
    assert dynamic_match.group_order == 50
    assert dynamic_match.spec.label == "DamagePercent 伤害倍率"
    assert dynamic_match.spec.help_text == "调整 DamagePercent 的伤害倍率。"
    assert dynamic_match.spec.effective == "next-encounter"


def test_module_requires_enabled_core_and_errors_are_not_duplicated(
    tmp_path: Path,
) -> None:
    environment = _environment(tmp_path)
    core_pack = _plugin_pack(
        environment,
        enabled=False,
    )
    module_pack = _plugin_pack(
        environment,
        pack_id="test-module-pack",
        plugin_id="test-module",
        enabled=True,
        activation_kind="module",
        activation_id="test-module-runtime",
        requires_core="test-core-runtime",
    )

    registry = build_plugin_registry(
        environment,
        {"packs": [core_pack, module_pack]},
    )
    module = registry.by_pack_id("test-module-pack")
    assert module is not None
    assert module.effective_enabled is False
    assert module.status == "plugin"
    core_disabled = [item for item in module.diagnostics if item.code == "core.disabled"]
    assert len(core_disabled) == 1
    assert core_disabled[0].severity == "warning"
    assert len(module.diagnostics) == len(set(module.diagnostics))


def test_missing_core_and_duplicate_ids_are_reported_once(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    first = _plugin_pack(environment)
    duplicate = {
        **first,
        "id": "test-duplicate-pack",
        "name": "重复插件包",
    }
    missing_core = _plugin_pack(
        environment,
        pack_id="test-missing-core-pack",
        plugin_id="test-missing-core",
        activation_kind="module",
        activation_id="test-missing-core-runtime",
        requires_core="missing-core-runtime",
    )

    registry = build_plugin_registry(
        environment,
        {"packs": [first, duplicate, missing_core]},
    )

    assert registry.error_count == 3
    for pack_id in ("test-core-pack", "test-duplicate-pack"):
        plugin = registry.by_pack_id(pack_id)
        assert plugin is not None
        codes = [item.code for item in plugin.diagnostics]
        assert codes.count("plugin.duplicate") == 1
        assert codes.count("activation.duplicate") == 1
        assert len(plugin.diagnostics) == len(set(plugin.diagnostics))
    module = registry.by_pack_id("test-missing-core-pack")
    assert module is not None
    assert [item.code for item in module.diagnostics].count("core.missing") == 1


def test_invalid_schema_identity_and_unowned_files_are_diagnosed(
    tmp_path: Path,
) -> None:
    environment = _environment(tmp_path)
    pack = _plugin_pack(
        environment,
        schema_plugin_id="another-plugin",
        include_schema_in_ledger=False,
    )

    registry = build_plugin_registry(environment, {"packs": [pack]})
    plugin = registry.by_pack_id("test-core-pack")

    assert plugin is not None
    assert plugin.status == "invalid"
    diagnostics = {item.code for item in plugin.diagnostics}
    assert "file.unowned" in diagnostics
    assert "schema.invalid" in diagnostics
    assert plugin.config_files[0].schema is None


def test_legacy_pack_without_manifest_remains_compatible(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    ledger = {
        "packs": [
            {
                "id": "legacy-pack",
                "name": "旧格式包",
                "version": "0.9.0",
                "enabled": True,
                "files": [{"path": "mod/dll/Legacy.dll"}],
            }
        ]
    }

    registry = build_plugin_registry(environment, ledger)
    plugin = registry.by_pack_id("legacy-pack")

    assert plugin is not None
    assert plugin.status == "legacy"
    assert plugin.activation_kind == "legacy"
    assert plugin.effective_enabled is True
    assert registry.plugin_count == 0
    assert registry.legacy_count == 1


def test_activation_snapshot_written_to_runtime_and_game_handoff(
    tmp_path: Path,
) -> None:
    environment = _environment(tmp_path)
    core_pack = _plugin_pack(environment)
    module_pack = _plugin_pack(
        environment,
        pack_id="test-module-pack",
        plugin_id="test-module",
        activation_kind="module",
        activation_id="test-module-runtime",
        requires_core="test-core-runtime",
    )
    invalid_pack = _plugin_pack(
        environment,
        pack_id="test-invalid-pack",
        plugin_id="test-invalid",
        activation_id="test-invalid-runtime",
        schema_plugin_id="different-plugin",
    )
    legacy_pack = {
        "id": "legacy-pack",
        "name": "旧格式包",
        "version": "0.9.0",
        "enabled": True,
        "files": [{"path": "mod/dll/Legacy.dll"}],
    }
    ledger = {
        "base_profile": "convergence.me3",
        "packs": [core_pack, module_pack, invalid_pack, legacy_pack],
    }
    profile_path = tmp_path / "generated" / "convergence-managed.me3"

    result = write_activation_snapshot(
        environment,
        ledger,
        profile_path=profile_path,
        profile_sha256="b" * 64,
    )

    document = json.loads(result.snapshot_path.read_text(encoding="utf-8"))
    assert validate_data(document, ProtocolKind.ACTIVATION_SNAPSHOT) == []
    assert result.runtime_path == environment.path("game_dir") / "mod/plugins/activation.json"
    assert result.snapshot_path.read_bytes() == result.runtime_path.read_bytes()
    assert result.snapshot_sha256 == result.runtime_sha256
    assert document["profile_file"] == "convergence-managed.me3"
    assert document["profile_sha256"] == "b" * 64
    assert document["summary"] == {
        "total_packs": 4,
        "plugin_count": 3,
        "legacy_count": 1,
        "plugin_error_count": 1,
        "effective_enabled_count": 3,
        "module_disabled_count": 0,
    }

    modules = {item["pack_id"]: item for item in document["activation_modules"]}
    assert modules["test-core-pack"]["active"] is True
    assert modules["test-module-pack"]["active"] is True
    assert modules["test-invalid-pack"]["active"] is False
    invalid = next(
        item for item in document["plugins"] if item["pack_id"] == "test-invalid-pack"
    )
    assert invalid["status"] == "invalid"
    assert invalid["effective_enabled"] is False
