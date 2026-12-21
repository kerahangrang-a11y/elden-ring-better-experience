from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor
except ImportError:  # pragma: no cover - optional GUI dependency
    Qt = None
    QColor = None

from er_mod_manager.services.plugins import (
    PluginConfigDescriptor,
    PluginDescriptor,
    PluginDiagnostic,
    PluginRegistry,
)
from er_mod_manager.ui.table_models import COLOR_MUTED, COLOR_OK, PluginTableModel


def _plugin_descriptor(
    *,
    pack_id: str = "better-exp-boss",
    enabled: bool = True,
    effective_enabled: bool = True,
    locked: bool = False,
    diagnostics: tuple[PluginDiagnostic, ...] = (),
) -> PluginDescriptor:
    config = PluginConfigDescriptor(
        id="config",
        name="增援配置",
        path="mod/config/Boss.ini",
        format="ini",
        schema_path="mod/config/Boss.schema.json",
        required=True,
        location=Path("Boss.ini"),
        schema_location=Path("Boss.schema.json"),
        exists=True,
        schema_exists=False,
        schema=None,
        sha256="config-sha",
    )
    return PluginDescriptor(
        pack_id=pack_id,
        name="更坏的体验：首领动态增援",
        version="1.2.16",
        enabled=enabled,
        locked=locked,
        source_file="首领动态增援.zip",
        source_sha256="source-sha",
        status="plugin",
        manifest_path="mod/plugins/plugin.json",
        manifest_sha256="manifest-sha",
        plugin_id="better-exp-boss",
        activation_kind="core",
        activation_id="better-exp-boss",
        requires_core=None,
        runtime_path="mod/bin/example.dll",
        runtime_location=Path("example.dll"),
        runtime_exists=True,
        runtime_sha256="runtime-sha",
        effective_enabled=effective_enabled,
        config_files=(config,),
        dependencies=(),
        capabilities=("boss-reinforcements",),
        diagnostics=diagnostics,
    )


@pytest.mark.skipif(Qt is None, reason="PySide6 optional GUI dependency is not installed")
def test_plugin_table_model_exposes_protocol_config_and_diagnostics() -> None:
    diagnostic = PluginDiagnostic(
        "warning",
        "config.schema_missing",
        "配置 schema 尚未提供",
    )
    descriptor = _plugin_descriptor(diagnostics=(diagnostic,))
    model = PluginTableModel()
    model.set_registry(
        PluginRegistry(plugins=(descriptor,), generated_at="now"),
        locked_pack_ids=frozenset({"locked-pack"}),
    )

    assert model.rowCount() == 1
    assert model.columnCount() == 6
    assert model.index(0, 2).data() == "1.2.16 · v2 核心"
    assert model.index(0, 3).data() == "已生效"
    assert model.index(0, 4).data() == "1 项 · 缺 Schema"
    assert model.index(0, 5).data() == "首领动态增援.zip"
    assert model.index(0, 1).data() == descriptor.name
    assert model.index(0, 3).data(Qt.ItemDataRole.ForegroundRole) == QColor(COLOR_OK)
    assert "config.schema_missing" in model.index(0, 3).data(Qt.ItemDataRole.ToolTipRole)
    assert "Boss.schema.json" not in model.index(0, 4).data(Qt.ItemDataRole.ToolTipRole)
    assert "缺少 Schema" in model.index(0, 4).data(Qt.ItemDataRole.ToolTipRole)


@pytest.mark.skipif(Qt is None, reason="PySide6 optional GUI dependency is not installed")
def test_plugin_table_model_routes_checkbox_changes_and_rejects_locked_rows() -> None:
    model = PluginTableModel()
    descriptor = _plugin_descriptor()
    locked = _plugin_descriptor(pack_id="core-pack", locked=True)
    model.set_registry(
        PluginRegistry(plugins=(descriptor, locked), generated_at="now"),
        locked_pack_ids=frozenset({"core-pack"}),
    )
    requests: list[tuple[str, bool]] = []
    model.pack_enabled_requested.connect(
        lambda pack_id, enabled: requests.append((pack_id, enabled))
    )

    checkbox = model.index(0, 0)
    assert checkbox.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
    assert model.setData(checkbox, Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole) is True
    assert requests == [("better-exp-boss", False)]
    assert checkbox.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Unchecked
    assert model.index(0, 3).data(Qt.ItemDataRole.ForegroundRole) == QColor(COLOR_MUTED)
    assert model.effective_count == 1

    locked_checkbox = model.index(1, 0)
    assert model.setData(
        locked_checkbox,
        Qt.CheckState.Unchecked,
        Qt.ItemDataRole.CheckStateRole,
    ) is False
    assert requests == [("better-exp-boss", False)]
    assert model.index(1, 3).data(Qt.ItemDataRole.ForegroundRole) == QColor(COLOR_OK)


@pytest.mark.skipif(Qt is None, reason="PySide6 optional GUI dependency is not installed")
def test_plugin_table_model_rejects_stale_toggle_rollback() -> None:
    model = PluginTableModel()
    model.set_registry(
        PluginRegistry(plugins=(_plugin_descriptor(),), generated_at="now")
    )
    checkbox = model.index(0, 0)

    assert model.setData(
        checkbox, Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole
    )
    assert model.index(0, 3).data() == "已停用"
    assert model.reject_pack_enabled_request("better-exp-boss", False) is True
    assert checkbox.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
    assert model.index(0, 3).data() == "已生效"

    assert model.setData(
        checkbox, Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole
    )
    assert model.setData(checkbox, Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    assert model.reject_pack_enabled_request("better-exp-boss", False) is False
    assert checkbox.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked


@pytest.mark.skipif(Qt is None, reason="PySide6 optional GUI dependency is not installed")
def test_plugin_table_model_blocks_duplicate_pending_toggle() -> None:
    model = PluginTableModel()
    model.set_registry(
        PluginRegistry(plugins=(_plugin_descriptor(),), generated_at="now")
    )

    assert model.begin_pack_request("better-exp-boss", False) is True
    assert model.begin_pack_request("better-exp-boss", True) is False
    assert model.is_pending(0) is True
    assert model.index(0, 3).data() == "处理中"
    assert not (
        model.flags(model.index(0, 0))
        & Qt.ItemFlag.ItemIsUserCheckable
    )

    assert model.finish_pack_request("better-exp-boss") is True
    assert model.is_pending(0) is False
    assert model.index(0, 3).data() == "已生效"
