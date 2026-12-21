from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication, QMessageBox
except ImportError:  # pragma: no cover - optional GUI dependency
    QApplication = None
    QMessageBox = None

from er_mod_manager.services.environment import load_environment
from er_mod_manager.services.ini_config import parse_ini_entries
from er_mod_manager.services.installer import install_pack
from er_mod_manager.services.plugin_schemas import PluginConfigSchema


def _make_environment(tmp_path: Path):
    game_dir = tmp_path / "Game"
    me3_dir = game_dir / "me3"
    save_dir = tmp_path / "Saves"
    (game_dir / "mod").mkdir(parents=True)
    me3_dir.mkdir()
    save_dir.mkdir()
    (game_dir / "eldenring.exe").write_bytes(b"exe")
    (me3_dir / "me3.exe").write_bytes(b"me3")
    (me3_dir / "convergence.me3").write_text(
        """
profileVersion = "v1"

[[supports]]
game = "eldenring"

[[package]]
id = "base-pack"
path = "./../mod"
""".strip(),
        encoding="utf-8",
    )
    root = tmp_path.as_posix()
    config = tmp_path / "manager.toml"
    config.write_text(
        f"""
schema_version = 1

[paths]
workspace_dir = "{root}"
game_dir = "{game_dir.as_posix()}"
game_exe = "{(game_dir / "eldenring.exe").as_posix()}"
me3_exe = "{(me3_dir / "me3.exe").as_posix()}"
me3_profiles_dir = "{me3_dir.as_posix()}"
mod_library_dir = "{(tmp_path / "library").as_posix()}"
runtime_dir = "{(tmp_path / "runtime").as_posix()}"
generated_profiles_dir = "{(tmp_path / "runtime/generated").as_posix()}"
logs_dir = "{(tmp_path / "logs").as_posix()}"
save_source_dir = "{save_dir.as_posix()}"
save_backup_dir = "{(tmp_path / "backups").as_posix()}"

[launch]
offline_only = true
snapshot_before_launch = true
snapshot_after_clean_exit = true

[retention]
auto_snapshots_keep = 20
manual_snapshots_keep = 0
never_delete_crash_preserved = true

[git]
enabled = true
manual_commit_only = true
""".strip(),
        encoding="utf-8",
    )
    return load_environment(config)


@pytest.mark.skipif(QApplication is None, reason="PySide6 optional GUI dependency is not installed")
def test_dialog_saves_before_switching_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from er_mod_manager.ui.pack_files_dialog import PackFilesDialog

    environment = _make_environment(tmp_path)
    archive = tmp_path / "ui-pack.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("pack/mod/config/A.ini", "value=1\n")
        package.writestr("pack/mod/config/B.ini", "value=2\n")
    install_pack(
        environment,
        archive,
        pack_id="ui-pack",
        name="界面测试包",
        version="1.0.0",
        process_checker=lambda: (),
    )

    app = QApplication.instance() or QApplication([])
    dialog = PackFilesDialog(environment, "ui-pack", process_checker=lambda: ())
    assert dialog.file_path.text() == "mod/config/A.ini"
    dialog.editor.setPlainText("value=9\n")
    assert dialog.dirty is True
    assert dialog.save_button.isEnabled() is True
    assert QMessageBox is not None
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )

    dialog.file_table.setCurrentCell(1, 0)
    app.processEvents()

    assert (environment.path("game_dir") / "mod/config/A.ini").read_text(
        encoding="utf-8"
    ) == "value=9\n"
    assert dialog.current_path == "mod/config/B.ini"
    assert dialog.file_table.currentRow() == 1
    assert dialog.current_row == 1
    assert dialog.dirty is False
    assert dialog.editor.toPlainText() == "value=2\n"
    dialog.close()


@pytest.mark.skipif(QApplication is None, reason="PySide6 optional GUI dependency is not installed")
def test_visual_config_controls_sync_raw_text_and_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PySide6.QtWidgets import QComboBox, QSpinBox

    from er_mod_manager.ui.pack_files_dialog import PackFilesDialog

    environment = _make_environment(tmp_path)
    archive = tmp_path / "visual-config.zip"
    ini_text = (
        "[BetterExperience.BossReinforcements]\n"
        "; 权重范围与难度说明\n"
        "Enabled=true\n"
        "Mode=Adaptive\n"
        "MaxFieldUnits=6\n"
        "BossSpawnDelaySeconds=1.0\n"
    )
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("pack/mod/config/Boss.ini", ini_text)
    install_pack(
        environment,
        archive,
        pack_id="visual-config",
        name="可视化配置测试",
        version="1.0.0",
        process_checker=lambda: (),
    )

    app = QApplication.instance() or QApplication([])
    dialog = PackFilesDialog(environment, "visual-config", process_checker=lambda: ())
    assert dialog.view_tabs.isTabEnabled(0) is True
    assert dialog.view_tabs.currentIndex() == 0
    entries = parse_ini_entries(ini_text)
    cap_entry = next(entry for entry in entries if entry.key == "MaxFieldUnits")
    cap_widget = dialog.config_panel.control_for(cap_entry.line_index)
    assert cap_widget is not None
    spin = cap_widget.findChild(QSpinBox)
    assert spin is not None
    spin.setValue(8)
    app.processEvents()
    assert "MaxFieldUnits=8\n" in dialog.editor.toPlainText()
    assert dialog.dirty is True

    mode_entry = next(entry for entry in entries if entry.key == "Mode")
    mode_widget = dialog.config_panel.control_for(mode_entry.line_index)
    assert mode_widget is not None
    combo = mode_widget if isinstance(mode_widget, QComboBox) else mode_widget.findChild(QComboBox)
    assert combo is not None
    combo.setCurrentIndex(combo.findData("Squad"))
    app.processEvents()
    assert "Mode=Squad\n" in dialog.editor.toPlainText()

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )
    assert dialog._save_current() is True
    saved = environment.path("game_dir") / "mod/config/Boss.ini"
    saved_text = saved.read_text(encoding="utf-8")
    assert "MaxFieldUnits=8\n" in saved_text
    assert "Mode=Squad\n" in saved_text
    assert "; 权重范围与难度说明\n" in saved_text
    dialog.close()


@pytest.mark.skipif(QApplication is None, reason="PySide6 optional GUI dependency is not installed")
def test_schema_backed_config_panel_reports_static_and_dynamic_counts(
    tmp_path: Path,
) -> None:
    from er_mod_manager.ui.ini_config_panel import IniConfigPanel

    schema_path = tmp_path / "config.schema.json"
    schema_path.write_text(
        json.dumps(
            {
                "kind": "plugin-config-schema",
                "schema_version": 2,
                "plugin_id": "panel-test",
                "format": "ini-key-value",
                "groups": [
                    {
                        "id": "general",
                        "label": "基础",
                        "fields": [
                            {
                                "section": "Panel",
                                "key": "Enabled",
                                "kind": "bool",
                                "label": "启用",
                                "help": "控制测试插件。",
                                "default": True,
                            }
                        ],
                    }
                ],
                "dynamic_rules": [
                    {
                        "id": "plan-value",
                        "section_prefix": "Plan.",
                        "key": "Value",
                        "label_template": "{keyword} 数值",
                        "help_template": "调整 {keyword} 的数值。",
                        "spec": {
                            "kind": "int",
                            "label": "数值",
                            "help": "调整数值。",
                            "minimum": 0,
                            "maximum": 100,
                            "default": 10,
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    schema = PluginConfigSchema.load(schema_path, expected_plugin_id="panel-test")
    _app = QApplication.instance() or QApplication([])
    panel = IniConfigPanel()
    panel.load_text("[Panel]\nEnabled=true\n", schema)

    assert schema.field_count == 1
    assert schema.dynamic_rule_count == 1
    assert "1 个静态字段 + 1 条动态规则" in panel.summary.text()
    panel.close()


@pytest.mark.skipif(QApplication is None, reason="PySide6 optional GUI dependency is not installed")
def test_main_window_reverts_checkbox_when_plugin_toggle_is_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from PySide6.QtCore import QSignalBlocker, Qt

    import er_mod_manager.ui.main_window as main_window_module
    from er_mod_manager.ui.main_window import MainWindow

    environment = _make_environment(tmp_path)
    archive = tmp_path / "toggle-pack.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("pack/mod/dll/Toggle.dll", b"dll")
    install_pack(
        environment,
        archive,
        pack_id="toggle-pack",
        name="切换测试包",
        version="1.0.0",
        native_paths=["mod/dll/Toggle.dll"],
        process_checker=lambda: (),
    )

    _app = QApplication.instance() or QApplication([])
    window = MainWindow(environment.config_path)
    model = window.plugin_model
    index = model.index(model.row_for_pack("toggle-pack"), 0)
    assert index.isValid()
    initial_state = index.data(Qt.ItemDataRole.CheckStateRole)
    requested_state = (
        Qt.CheckState.Unchecked
        if initial_state == Qt.CheckState.Checked
        else Qt.CheckState.Checked
    )

    with QSignalBlocker(model):
        assert model.setData(index, requested_state, Qt.ItemDataRole.CheckStateRole)
    assert index.data(Qt.ItemDataRole.CheckStateRole) == requested_state

    monkeypatch.setattr(
        main_window_module,
        "running_game_processes",
        lambda: ("eldenring.exe",),
    )
    window._set_pack_enabled(
        "toggle-pack",
        requested_state == Qt.CheckState.Checked,
    )

    restored = window.plugin_model.index(
        window.plugin_model.row_for_pack("toggle-pack"),
        0,
    )
    assert restored.data(Qt.ItemDataRole.CheckStateRole) == initial_state
    assert not window.banner.isHidden()
    assert "拒绝切换插件" in window.banner.text()
    window.close()
