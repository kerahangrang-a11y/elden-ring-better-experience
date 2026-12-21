from __future__ import annotations

import json
import os
import time
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover - optional GUI dependency
    QApplication = None
    Qt = None

from er_mod_manager.services.environment import load_environment
from er_mod_manager.services.ini_config import parse_ini_entries
from er_mod_manager.services.installer import install_pack, set_pack_enabled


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


def _install_legacy_pack(
    environment,
    tmp_path: Path,
    pack_id: str,
    name: str,
    dll_name: str,
) -> None:
    archive = tmp_path / f"{pack_id}.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr(f"pack/mod/dll/{dll_name}", b"dll")
        package.writestr("pack/mod/config/config.ini", "Enabled=true\n")
    install_pack(
        environment,
        archive,
        pack_id=pack_id,
        name=name,
        version="1.0.0",
        native_paths=[f"mod/dll/{dll_name}"],
        process_checker=lambda: (),
    )


def _wait_until(app, predicate, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    app.processEvents()
    assert predicate(), "等待 Qt 后台任务超时"


@pytest.mark.skipif(QApplication is None, reason="PySide6 optional GUI dependency is not installed")
def test_plugin_workspace_separates_enabled_and_disabled_pages(tmp_path: Path) -> None:
    from er_mod_manager.ui.main_window import MainWindow

    environment = _make_environment(tmp_path)
    _install_legacy_pack(environment, tmp_path, "alpha", "Alpha Core", "Alpha.dll")
    _install_legacy_pack(environment, tmp_path, "beta", "Beta Support", "Beta.dll")
    set_pack_enabled(environment, "beta", False, process_checker=lambda: ())

    app = QApplication.instance() or QApplication([])
    window = MainWindow(environment.config_path)
    try:
        assert window.stack.count() == 7
        assert window.plugin_model.rowCount() == 2
        assert window.plugin_page.proxy.rowCount() == 1
        assert window.plugin_page.selected_pack_id() == "alpha"
        assert not hasattr(window.plugin_page, "status_filter")
        assert not hasattr(window.plugin_page, "deleteRequested")

        window.plugin_page.search_input.setText("Beta")
        app.processEvents()
        assert window.plugin_page.proxy.rowCount() == 0
        assert window.plugin_page.selected_pack_id() is None

        window.plugin_page.search_input.clear()
        app.processEvents()
        assert window.plugin_page.proxy.rowCount() == 1
        assert window.plugin_page.selected_pack_id() == "alpha"

        assert window.disabled_plugins_page.table.rowCount() == 1
        assert window.disabled_plugins_page.descriptor("beta") is not None
        assert window.disabled_plugins_page.descriptor("alpha") is None

        window._show_page(1)
        assert window.page_title.text() == "停用插件"
        window._show_page(2)
        assert window.page_title.text() == "备份与归档"
        assert window.storage_page.table.rowCount() == 1
        assert window.storage_page.table.item(0, 3).text() == "使用中"
        window._show_page(3)
        assert window.page_title.text() == "Profile 加载链"
        window._show_page(4)
        assert window.page_title.text() == "启动入口"
        assert window.launch_entries_page.launch_table.rowCount() == 0
        window._show_page(5)
        assert window.page_title.text() == "环境诊断"
        assert window.diagnostics_page.environment_table.rowCount() > 0
        assert not hasattr(window.diagnostics_page, "launch_table")
        window._show_page(6)
        assert window.page_title.text() == "操作记录"
    finally:
        window.close()


@pytest.mark.skipif(QApplication is None, reason="PySide6 optional GUI dependency is not installed")
def test_disabled_plugin_delete_requires_confirmation_and_updates_window(
    tmp_path: Path,
) -> None:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox, QPushButton

    from er_mod_manager.ui.main_window import MainWindow

    environment = _make_environment(tmp_path)
    _install_legacy_pack(environment, tmp_path, "alpha", "Alpha Core", "Alpha.dll")
    _install_legacy_pack(environment, tmp_path, "beta", "Beta Support", "Beta.dll")
    set_pack_enabled(environment, "beta", False, process_checker=lambda: ())

    app = QApplication.instance() or QApplication([])
    window = MainWindow(environment.config_path)
    try:
        page = window.disabled_plugins_page
        assert page.table.rowCount() == 1
        actions = page.table.cellWidget(0, 5)
        buttons = actions.findChildren(QPushButton)
        delete_button = next(
            button
            for button in buttons
            if button.objectName() == "iconDangerButton"
        )
        assert delete_button.accessibleName() == "删除 Beta Support"

        dialogs: list[QMessageBox | None] = []

        def close_dialog(button_text: str) -> None:
            def close() -> None:
                modal = QApplication.activeModalWidget()
                if modal is None:
                    QTimer.singleShot(10, close)
                    return
                if isinstance(modal, QMessageBox):
                    dialogs.append(modal)
                    for button in modal.buttons():
                        if button.text().replace("&", "") == button_text:
                            button.click()
                            return
                modal.reject()

            QTimer.singleShot(0, close)

        close_dialog("取消")
        delete_button.click()
        app.processEvents()
        assert dialogs
        assert dialogs[0] is not None
        assert dialogs[0].windowTitle() == "删除停用插件"
        assert "Beta Support" in dialogs[0].text()
        assert "输入归档和备份文件会保留" in dialogs[0].informativeText()
        assert "此操作不可撤销" in dialogs[0].informativeText()
        assert page.descriptor("beta") is not None
        assert window.plugin_registry is not None
        assert any(plugin.pack_id == "beta" for plugin in window.plugin_registry.plugins)

        close_dialog("删除")
        delete_button.click()
        app.processEvents()
        assert page.table.rowCount() == 0
        assert window.plugin_registry is not None
        assert not any(
            plugin.pack_id == "beta"
            for plugin in window.plugin_registry.plugins
        )
        assert "永久删除 Beta Support" in window.banner.text()
        assert window.activity_page.activity_list.count() == 1
    finally:
        window.close()


@pytest.mark.skipif(QApplication is None, reason="PySide6 optional GUI dependency is not installed")
def test_storage_page_protects_referenced_archive_and_deletes_backup(
    tmp_path: Path,
) -> None:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox, QPushButton

    from er_mod_manager.ui.main_window import MainWindow

    environment = _make_environment(tmp_path)
    archive_root = tmp_path / "输入归档Incomed/待评估输入"
    archive_root.mkdir(parents=True)
    archive = archive_root / "storage-pack.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("pack/mod/dll/Storage.dll", b"dll")
        package.writestr("pack/mod/config/config.ini", "Enabled=true\n")
    extracted_dir = archive_root / "storage-pack"
    extracted_dir.mkdir()
    (extracted_dir / "payload.txt").write_text("payload", encoding="utf-8")
    backup = tmp_path / "Archives备份/old-build/source.zip"
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"backup")
    install_pack(
        environment,
        archive,
        pack_id="storage-pack",
        name="Storage Pack",
        version="1.0.0",
        native_paths=["mod/dll/Storage.dll"],
        process_checker=lambda: (),
    )

    app = QApplication.instance() or QApplication([])
    window = MainWindow(environment.config_path)
    try:
        window._show_page(2)
        page = window.storage_page
        assert window.page_title.text() == "备份与归档"
        assert "项可清理" in window.page_subtitle.text()
        assert window.storage_inventory is not None
        assert page.table.rowCount() == 3

        def row_for(name: str) -> int:
            for row in range(page.table.rowCount()):
                item = page.table.item(row, 1)
                if item is not None and item.text() == name:
                    return row
            raise AssertionError(f"未找到存储行：{name}")

        def action_buttons(row: int) -> tuple[QPushButton, QPushButton]:
            host = page.table.cellWidget(row, 6)
            assert host is not None
            buttons = {
                button.accessibleName(): button
                for button in host.findChildren(QPushButton)
            }
            reveal = next(
                button
                for name, button in buttons.items()
                if name.startswith("打开 ")
            )
            delete = next(
                button
                for name, button in buttons.items()
                if name.startswith("清理 ")
            )
            return reveal, delete

        archive_reveal, archive_delete = action_buttons(row_for("storage-pack.zip"))
        assert archive_reveal.isEnabled()
        assert not archive_delete.isEnabled()
        assert "仍被已安装插件引用" in archive_delete.toolTip()

        backup_row = row_for("old-build")
        backup_reveal, backup_delete = action_buttons(backup_row)
        assert backup_reveal.isEnabled()
        assert backup_delete.isEnabled()
        assert backup_delete.accessibleName() == "清理 old-build"

        dialogs: list[QMessageBox | None] = []

        def close_dialog(button_text: str) -> None:
            def close() -> None:
                modal = QApplication.activeModalWidget()
                if modal is None:
                    QTimer.singleShot(10, close)
                    return
                if isinstance(modal, QMessageBox):
                    dialogs.append(modal)
                    for button in modal.buttons():
                        if button.text().replace("&", "") == button_text:
                            button.click()
                            return
                modal.reject()

            QTimer.singleShot(0, close)

        close_dialog("取消")
        backup_delete.click()
        app.processEvents()
        assert dialogs
        assert dialogs[0] is not None
        assert dialogs[0].windowTitle() == "清理归档或备份"
        assert "项目备份" in dialogs[0].text()
        assert "old-build" in dialogs[0].text()
        assert "不会修改路径清单" in dialogs[0].informativeText()
        assert backup.exists()
        assert page.table.rowCount() == 3

        backup_row = row_for("old-build")
        _backup_reveal, backup_delete = action_buttons(backup_row)
        close_dialog("删除")
        backup_delete.click()
        app.processEvents()
        assert not backup.exists()
        assert page.table.rowCount() == 2
        assert "已删除项目备份 old-build" in window.banner.text()
        assert window.activity_page.activity_list.count() == 1
        assert archive.exists()
        assert extracted_dir.exists()
    finally:
        window.close()


@pytest.mark.skipif(QApplication is None, reason="PySide6 optional GUI dependency is not installed")
def test_async_refresh_and_toggle_update_manager_state(tmp_path: Path) -> None:
    from er_mod_manager.ui.main_window import MainWindow

    environment = _make_environment(tmp_path)
    _install_legacy_pack(environment, tmp_path, "async-pack", "Async Pack", "Async.dll")
    storage_backup = tmp_path / "Archives备份/async-old/source.zip"
    storage_backup.parent.mkdir(parents=True)
    storage_backup.write_bytes(b"backup")
    app = QApplication.instance() or QApplication([])
    window = MainWindow(
        environment.config_path,
        defer_initial_refresh=True,
        async_operations=True,
    )
    try:
        window.start_async_refresh()
        _wait_until(
            app,
            lambda: window.environment is not None
            and window.plugin_registry is not None
            and window.plugin_model.rowCount() == 1,
        )
        row = window.plugin_model.row_for_pack("async-pack")
        assert row >= 0
        index = window.plugin_model.index(row, 0)
        assert window.plugin_model.setData(
            index,
            Qt.CheckState.Unchecked,
            Qt.ItemDataRole.CheckStateRole,
        )
        _wait_until(
            app,
            lambda: (
                window.pack_ledger is not None
                and next(
                    item
                    for item in window.pack_ledger["packs"]
                    if item["id"] == "async-pack"
                )["enabled"]
                is False
                and not window.plugin_model.is_pending(
                    window.plugin_model.row_for_pack("async-pack")
                )
            ),
        )
        assert not window.plugin_model.is_enabled(
            window.plugin_model.row_for_pack("async-pack")
        )
        assert "已停用" in window.banner.text()
        assert window.activity_page.activity_list.count() == 1
        generated = next(
            path
            for path in environment.path("generated_profiles_dir").glob("*.me3")
        )
        assert "Async.dll" not in generated.read_text(encoding="utf-8")

        assert window.disabled_plugins_page.table.rowCount() == 1
        window.disabled_plugins_page.deleteRequested.emit("async-pack")
        _wait_until(
            app,
            lambda: window.plugin_registry is not None
            and not any(
                plugin.pack_id == "async-pack"
                for plugin in window.plugin_registry.plugins
            ),
        )
        assert window.disabled_plugins_page.table.rowCount() == 0
        assert "永久删除 Async Pack" in window.banner.text()
        assert window.activity_page.activity_list.count() == 2
        assert "Async.dll" not in generated.read_text(encoding="utf-8")

        assert window.storage_inventory is not None
        storage_item = next(
            item
            for item in window.storage_inventory.items
            if item.path == storage_backup.parent.resolve()
        )
        window.storage_page.deleteRequested.emit(storage_item.item_id)
        _wait_until(
            app,
            lambda: window.storage_inventory is not None
            and all(
                item.path != storage_backup.parent.resolve()
                for item in window.storage_inventory.items
            ),
        )
        assert not storage_backup.parent.exists()
        assert "已删除项目备份 async-old" in window.banner.text()
        assert window.activity_page.activity_list.count() == 3
    finally:
        window.close()


@pytest.mark.skipif(QApplication is None, reason="PySide6 optional GUI dependency is not installed")
def test_config_panel_search_modified_state_and_default_reset(
    tmp_path: Path,
) -> None:
    from er_mod_manager.services.plugin_schemas import PluginConfigSchema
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
                                "key": "Count",
                                "kind": "int",
                                "label": "数量",
                                "help": "测试数量。",
                                "minimum": 0,
                                "maximum": 10,
                                "default": 5,
                            },
                            {
                                "section": "Panel",
                                "key": "Name",
                                "kind": "text",
                                "label": "名称",
                                "help": "测试名称。",
                            },
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    schema = PluginConfigSchema.load(schema_path, expected_plugin_id="panel-test")
    text = "[Panel]\nCount=5\nName=Alpha\n"
    entries = parse_ini_entries(text)
    count_line = next(entry.line_index for entry in entries if entry.key == "Count")
    name_line = next(entry.line_index for entry in entries if entry.key == "Name")

    _app = QApplication.instance() or QApplication([])
    panel = IniConfigPanel()
    panel.load_text(text, schema)
    try:
        from PySide6.QtWidgets import QSpinBox

        control = panel.control_for(count_line)
        assert control is not None
        spin = control.findChild(QSpinBox)
        assert spin is not None
        spin.setValue(8)
        assert panel.modified_count == 1
        assert panel.modified_count_label.text() == "1 项已修改"
        assert not panel._modified_badges[count_line].isHidden()
        assert panel.reset_button_for(count_line).isEnabled()

        panel.modified_only.setChecked(True)
        assert not panel._field_rows[count_line].isHidden()
        assert panel._field_rows[name_line].isHidden()

        assert panel.reset_to_default(count_line) is True
        assert "Count=5" in panel.current_text()
        assert panel.modified_count == 0
        assert not panel.reset_button_for(count_line).isEnabled()

        panel.modified_only.setChecked(False)
        panel.search_input.setText("Name")
        assert panel._field_rows[count_line].isHidden()
        assert not panel._field_rows[name_line].isHidden()
    finally:
        panel.close()


@pytest.mark.skipif(QApplication is None, reason="PySide6 optional GUI dependency is not installed")
def test_pack_file_workspace_filters_paths_and_tracks_dirty_state(
    tmp_path: Path,
) -> None:
    from er_mod_manager.ui.pack_files_dialog import PackFilesDialog

    environment = _make_environment(tmp_path)
    archive = tmp_path / "files.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("pack/mod/config/A.ini", "value=1\n")
        package.writestr("pack/mod/config/B.ini", "value=2\n")
    install_pack(
        environment,
        archive,
        pack_id="files-pack",
        name="文件测试包",
        version="1.0.0",
        process_checker=lambda: (),
    )

    app = QApplication.instance() or QApplication([])
    dialog = PackFilesDialog(environment, "files-pack", process_checker=lambda: ())
    try:
        dialog.file_search_input.setText("B.ini")
        app.processEvents()
        assert dialog.file_table.isRowHidden(0) is True
        assert dialog.file_table.isRowHidden(1) is False

        dialog.file_search_input.clear()
        dialog.editor.setPlainText("value=9\n")
        assert dialog.dirty is True
        assert not dialog.dirty_badge.isHidden()
        dialog.editor.setPlainText("value=1\n")
        assert dialog.dirty is False
    finally:
        dialog.close()


@pytest.mark.skipif(QApplication is None, reason="PySide6 optional GUI dependency is not installed")
def test_launch_entries_page_supports_auto_manual_and_drop(tmp_path: Path) -> None:
    from PySide6.QtCore import QMimeData, QUrl

    from er_mod_manager.ui.launch_entries_page import LaunchEntryTable
    from er_mod_manager.ui.main_window import MainWindow

    environment = _make_environment(tmp_path)
    (tmp_path / "start-managed.cmd").write_text(
        '@echo off\npowershell.exe -File "%~dp0start-managed.ps1"\n',
        encoding="utf-8",
    )
    (tmp_path / "start-managed.ps1").write_text(
        "& $uvExe run er-mod-manager launch --config $configPath\n",
        encoding="utf-8",
    )
    (tmp_path / "sync.cmd").write_text(
        '@echo off\npowershell.exe -File "%~dp0sync.ps1"\n',
        encoding="utf-8",
    )
    (tmp_path / "sync.ps1").write_text(
        'Write-Host "before launching"\n',
        encoding="utf-8",
    )
    external_dir = tmp_path / "external"
    external_dir.mkdir()
    manual_entry = external_dir / "manual.cmd"
    manual_entry.write_text("@echo off\nrem manual\n", encoding="utf-8")
    dropped_entry = external_dir / "dropped.bat"
    dropped_entry.write_text("@echo off\nrem dropped\n", encoding="utf-8")

    app = QApplication.instance() or QApplication([])
    window = MainWindow(environment.config_path)
    try:
        page = window.launch_entries_page
        assert window.launch_entries is not None
        assert window.launch_entries.total_count == 2
        assert window.launch_entries.linked_count == 1
        assert page.launch_table.rowCount() == 2
        assert page.metric_launch_entries.value_label.text() == "1 / 2"
        assert page.metric_auto_entries.value_label.text() == "1"
        assert page.metric_unrecognized_entries.value_label.text() == "1"
        assert page.choose_entry_button.text() == "选择入口文件"
        assert not page.run_entry_button.icon().isNull()

        sync_row = next(
            row
            for row in range(page.launch_table.rowCount())
            if page.launch_table.item(row, 3).text().endswith("sync.cmd")
        )
        page.launch_table.selectRow(sync_row)
        app.processEvents()
        assert not page.run_entry_button.isEnabled()
        assert not page.remove_manual_button.isEnabled()

        window._register_launch_entry(str(manual_entry))
        app.processEvents()
        manual = window.launch_entries.entry_for(manual_entry)
        assert manual is not None
        assert manual.status_label == "人工接入"
        assert manual.source_label == "人工"
        manual_row = next(
            row
            for row in range(page.launch_table.rowCount())
            if page.launch_table.item(row, 3).text().endswith("manual.cmd")
        )
        page.launch_table.selectRow(manual_row)
        app.processEvents()
        assert page.run_entry_button.isEnabled()
        assert page.remove_manual_button.isEnabled()

        page.launch_table.pathsDropped.emit([str(dropped_entry)])
        app.processEvents()
        dropped = window.launch_entries.entry_for(dropped_entry)
        assert dropped is not None
        assert dropped.manual_registered is True
        assert dropped.status == "linked_manual"

        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(dropped_entry))])
        dropped_paths = LaunchEntryTable._entry_paths(mime)
        assert len(dropped_paths) == 1
        assert Path(dropped_paths[0]).resolve() == dropped_entry.resolve()
        invalid_mime = QMimeData()
        invalid_text = external_dir / "not-a-command.txt"
        invalid_text.write_text("text", encoding="utf-8")
        invalid_mime.setUrls([QUrl.fromLocalFile(str(invalid_text))])
        assert LaunchEntryTable._entry_paths(invalid_mime) == []

        window._remove_launch_entry(str(manual_entry))
        app.processEvents()
        assert window.launch_entries.entry_for(manual_entry) is None
        assert window.activity_page.activity_list.count() >= 3
    finally:
        window.close()
