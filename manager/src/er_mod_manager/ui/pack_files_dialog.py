from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.installer import (
    PackInstallError,
    load_pack_ledger,
    running_game_processes,
)
from er_mod_manager.services.pack_files import (
    PackFileInfo,
    PackTextDocument,
    list_pack_files,
    original_pack_file_exists,
    read_pack_text_file,
    restore_pack_file_original,
    save_pack_text_file,
)
from er_mod_manager.services.plugin_schemas import PluginConfigSchema
from er_mod_manager.services.plugins import PluginDescriptor, build_plugin_registry
from er_mod_manager.ui.icons import lucide_qicon
from er_mod_manager.ui.ini_config_panel import IniConfigPanel

COLOR_OK = "#63c291"
COLOR_WARN = "#e2b45d"
COLOR_DANGER = "#ea7b83"
COLOR_MUTED = "#8e96a3"
COLOR_TEXT = "#d8dce2"
VISUAL_CONFIG_SUFFIXES = frozenset({".ini", ".cfg", ".conf", ".toml", ".txt"})


class PackFilesDialog(QDialog):
    changed = Signal()

    def __init__(
        self,
        environment: EnvironmentSnapshot,
        pack_id: str,
        parent: QWidget | None = None,
        process_checker: Callable[[], tuple[str, ...]] = running_game_processes,
    ) -> None:
        super().__init__(parent)
        self.environment = environment
        self.pack_id = pack_id
        self.process_checker = process_checker
        self.file_infos: tuple[PackFileInfo, ...] = ()
        self.current_document: PackTextDocument | None = None
        self.current_path: str | None = None
        self.current_row = -1
        self.loading = False
        self.dirty = False
        self.panel_syncing = False
        self.plugin_descriptor: PluginDescriptor | None = None

        ledger = load_pack_ledger(environment)
        if ledger is None:
            raise PackInstallError("安装账本不存在")
        pack = next((item for item in ledger["packs"] if item["id"] == pack_id), None)
        if pack is None:
            raise PackInstallError(f"安装账本中没有插件：{pack_id}")
        self.pack = pack
        self._refresh_plugin_metadata(ledger)

        self.setObjectName("packFilesDialog")
        self.setWindowTitle(f"{pack['name']} · 文件配置")
        self.resize(1040, 680)
        self.setMinimumSize(860, 560)
        self._build_ui()
        self._reload_files()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(12)
        title_layout = QVBoxLayout()
        title_layout.setSpacing(3)
        title = QLabel(str(self.pack["name"]))
        title.setObjectName("dialogTitle")
        self.pack_summary = QLabel("")
        self.pack_summary.setObjectName("muted")
        title_layout.addWidget(title)
        title_layout.addWidget(self.pack_summary)
        header.addLayout(title_layout, 1)
        state = QLabel(str(self.pack.get("version", "")))
        state.setObjectName("versionTag")
        header.addWidget(state, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_file_list())
        splitter.addWidget(self._build_editor_panel())
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 5)
        splitter.setSizes([360, 640])
        layout.addWidget(splitter, 1)

    def _build_file_list(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("filePanel")
        panel.setMinimumWidth(320)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        title_row = QHBoxLayout()
        title = QLabel("包内文件")
        title.setObjectName("sectionHeader")
        self.file_count_label = QLabel("")
        self.file_count_label.setObjectName("muted")
        title_row.addWidget(title)
        title_row.addStretch(1)
        title_row.addWidget(self.file_count_label)
        layout.addLayout(title_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(7)
        self.file_search_input = QLineEdit()
        self.file_search_input.setPlaceholderText("搜索文件路径")
        self.file_search_input.setClearButtonEnabled(True)
        filter_row.addWidget(self.file_search_input, 1)
        self.file_status_filter = QComboBox()
        self.file_status_filter.addItem("全部", "all")
        self.file_status_filter.addItem("已修改", "modified")
        self.file_status_filter.addItem("只读", "readonly")
        self.file_status_filter.addItem("缺失", "missing")
        self.file_status_filter.setMinimumWidth(86)
        filter_row.addWidget(self.file_status_filter)
        layout.addLayout(filter_row)

        self.file_table = QTableWidget(0, 3)
        self.file_table.setObjectName("fileTable")
        self.file_table.setHorizontalHeaderLabels(["文件", "状态", "大小"])
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.horizontalHeader().setHighlightSections(False)
        self.file_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.file_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.file_table.setAlternatingRowColors(True)
        self.file_table.setShowGrid(False)
        header_view = self.file_table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.file_table.setColumnWidth(1, 84)
        self.file_table.setColumnWidth(2, 76)
        self.file_table.currentCellChanged.connect(self._on_current_cell_changed)
        layout.addWidget(self.file_table, 1)
        self.file_search_input.textChanged.connect(self._apply_file_filter)
        self.file_status_filter.currentIndexChanged.connect(self._apply_file_filter)
        return panel

    def _build_editor_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("filePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        file_heading = QHBoxLayout()
        file_heading.setSpacing(8)
        self.file_path = QLabel("未选择文件")
        self.file_path.setObjectName("filePath")
        self.file_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.file_path.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        file_heading.addWidget(self.file_path, 1)
        self.dirty_badge = QLabel("未保存")
        self.dirty_badge.setObjectName("modifiedBadge")
        self.dirty_badge.hide()
        file_heading.addWidget(self.dirty_badge)
        layout.addLayout(file_heading)

        self.file_meta = QLabel("")
        self.file_meta.setObjectName("muted")
        self.file_meta.setWordWrap(True)
        self.file_meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.file_meta)

        self.editor = QPlainTextEdit()
        self.editor.setObjectName("configEditor")
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        fixed_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        fixed_font.setPointSize(10)
        self.editor.setFont(fixed_font)
        self.editor.textChanged.connect(self._on_text_changed)

        self.view_tabs = QTabWidget()
        self.view_tabs.setObjectName("configTabs")
        self.config_panel = IniConfigPanel()
        self.config_panel.textChanged.connect(self._on_config_panel_changed)
        self.view_tabs.addTab(self.config_panel, "可视化配置")
        raw_page = QWidget()
        raw_layout = QVBoxLayout(raw_page)
        raw_layout.setContentsMargins(0, 0, 0, 0)
        raw_layout.addWidget(self.editor)
        self.view_tabs.addTab(raw_page, "原始文本")
        self.view_tabs.currentChanged.connect(self._on_view_tab_changed)
        layout.addWidget(self.view_tabs, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.feedback = QLabel("")
        self.feedback.setObjectName("muted")
        self.feedback.setWordWrap(True)
        footer.addWidget(self.feedback, 1)

        self.reload_button = QPushButton("重新载入")
        self.reload_button.setObjectName("secondaryButton")
        self.reload_button.setIcon(lucide_qicon("refresh-cw", size=16))
        self.reload_button.setIconSize(QSize(16, 16))
        self.reload_button.clicked.connect(self._reload_current)
        footer.addWidget(self.reload_button)

        self.restore_button = QPushButton("还原原始版本")
        self.restore_button.setObjectName("secondaryButton")
        self.restore_button.setIcon(lucide_qicon("rotate-ccw", size=16))
        self.restore_button.setIconSize(QSize(16, 16))
        self.restore_button.clicked.connect(self._restore_current)
        footer.addWidget(self.restore_button)

        self.save_button = QPushButton("保存")
        self.save_button.setObjectName("primaryButton")
        self.save_button.setIcon(
            lucide_qicon(
                "save",
                size=16,
                color="#071d1a",
                active_color="#071d1a",
                selected_color="#071d1a",
            )
        )
        self.save_button.setIconSize(QSize(16, 16))
        self.save_button.setEnabled(False)
        self.save_button.clicked.connect(self._save_current)
        footer.addWidget(self.save_button)
        layout.addLayout(footer)
        return panel

    @staticmethod
    def _format_size(size: int | None) -> str:
        if size is None:
            return "-"
        if size < 1024:
            return f"{size} B"
        if size < 1024 * 1024:
            return f"{size / 1024:.1f} KiB"
        return f"{size / (1024 * 1024):.2f} MiB"

    @staticmethod
    def _status_color(info: PackFileInfo) -> str:
        if not info.exists:
            return COLOR_DANGER
        if info.modified:
            return COLOR_OK
        if not info.ledger_matches:
            return COLOR_WARN
        if not info.editable:
            return COLOR_MUTED
        return COLOR_TEXT

    def _update_pack_summary(self) -> None:
        enabled = self.pack.get("enabled", True) is not False
        modified = sum(1 for info in self.file_infos if info.modified)
        descriptor = self.plugin_descriptor
        if descriptor is None or descriptor.status == "legacy":
            plugin_label = "旧格式包"
        elif descriptor.status == "invalid":
            plugin_label = f"插件异常（{len(descriptor.diagnostics)} 项诊断）"
        else:
            plugin_label = (
                "插件 v2 · schema 就绪"
                if descriptor.schema_ready
                else "插件 v2 · 缺少配置 schema"
            )
        self.pack_summary.setText(
            f"{self.pack_id} · {plugin_label} · {'已启用' if enabled else '已停用'} · "
            f"{len(self.file_infos)} 个文件 · {modified} 项配置已修改"
        )

    def _reload_files(
        self,
        select_path: str | None = None,
        *,
        clear_feedback: bool = True,
    ) -> None:
        target_path = select_path or self.current_path
        ledger = load_pack_ledger(self.environment)
        if ledger is not None:
            self._refresh_plugin_metadata(ledger)
        try:
            infos = list_pack_files(self.environment, self.pack_id)
        except PackInstallError as exc:
            self._set_feedback(str(exc), "danger")
            return

        self.file_infos = infos
        self._update_pack_summary()
        self.loading = True
        self.file_table.setRowCount(len(infos))
        target_row = -1
        for row, info in enumerate(infos):
            name_item = QTableWidgetItem(info.path)
            status_item = QTableWidgetItem(info.status)
            status_item.setForeground(QColor(self._status_color(info)))
            size_item = QTableWidgetItem(self._format_size(info.size))
            size_item.setForeground(QColor(COLOR_MUTED))
            self.file_table.setItem(row, 0, name_item)
            self.file_table.setItem(row, 1, status_item)
            self.file_table.setItem(row, 2, size_item)
            self.file_table.setRowHeight(row, 34)
            if info.path == target_path:
                target_row = row
        if target_row < 0 and infos:
            target_row = 0
        self.loading = False
        self.file_count_label.setText(f"{len(infos)} 个文件")
        self._apply_file_filter()

        if target_row >= 0:
            self.file_table.setCurrentCell(target_row, 0)
            self._load_row(target_row)
        else:
            self._show_empty_editor("该插件没有安装文件")
        if clear_feedback:
            self._set_feedback("", "muted")

    def _show_empty_editor(self, message: str) -> None:
        self.loading = True
        self.current_document = None
        self.current_path = None
        self.current_row = -1
        self.editor.clear()
        self.editor.setReadOnly(True)
        self.editor.setPlaceholderText(message)
        self.config_panel.clear()
        self.view_tabs.setTabEnabled(0, False)
        self.view_tabs.setCurrentIndex(1)
        self.file_path.setText("未选择文件")
        self.file_meta.setText("")
        self.loading = False
        self._set_dirty(False)
        self.reload_button.setEnabled(False)
        self.restore_button.setEnabled(False)

    def _load_row(self, row: int) -> None:
        if not (0 <= row < len(self.file_infos)):
            return
        info = self.file_infos[row]
        self.current_row = row
        self.current_path = info.path
        self.file_path.setText(info.path)
        self.file_path.setToolTip(str(info.location))
        self.reload_button.setEnabled(True)
        restore_available = info.modified and original_pack_file_exists(
            self.environment,
            self.pack_id,
            info.path,
        )
        self.restore_button.setEnabled(restore_available)

        if not info.editable or not info.exists:
            self.loading = True
            self.current_document = None
            self.editor.clear()
            self.editor.setReadOnly(True)
            self.config_panel.clear()
            self.view_tabs.setTabEnabled(0, False)
            self.view_tabs.setCurrentIndex(1)
            self.editor.setPlaceholderText(
                "文件缺失" if not info.exists else "二进制或超过 2 MiB，只读展示"
            )
            self.file_meta.setText(f"{info.status} · {info.location}")
            self.loading = False
            self._set_dirty(False)
            return

        try:
            document = read_pack_text_file(self.environment, self.pack_id, info.path)
        except PackInstallError as exc:
            self.loading = True
            self.current_document = None
            self.editor.clear()
            self.editor.setReadOnly(True)
            self.config_panel.clear()
            self.view_tabs.setTabEnabled(0, False)
            self.view_tabs.setCurrentIndex(1)
            self.editor.setPlaceholderText(str(exc))
            self.file_meta.setText(f"{info.status} · {info.location}")
            self.loading = False
            self._set_dirty(False)
            return

        self.current_document = document
        self.loading = True
        self.editor.setReadOnly(False)
        self.editor.setPlaceholderText("")
        self.editor.setPlainText(document.text)
        self.editor.document().setModified(False)
        self.loading = False
        self._load_config_panel(document.text, info.path)
        encoding_label = document.encoding.upper()
        newline_label = {"\n": "LF", "\r\n": "CRLF", "\r": "CR"}[document.newline]
        self.file_meta.setText(
            f"{info.status} · {encoding_label} / {newline_label} · {info.location}"
        )
        self._set_dirty(False)

    def _on_current_cell_changed(
        self,
        current_row: int,
        _current_column: int,
        _previous_row: int,
        _previous_column: int,
    ) -> None:
        if self.loading or current_row < 0 or current_row >= len(self.file_infos):
            return
        new_path = self.file_infos[current_row].path
        if new_path == self.current_path:
            return
        if not self._confirm_unsaved_changes():
            self._select_row_for_path(self.current_path)
            return
        self._set_feedback("", "muted")
        target_row = next(
            (index for index, info in enumerate(self.file_infos) if info.path == new_path),
            -1,
        )
        if target_row < 0:
            return
        self.loading = True
        self.file_table.setCurrentCell(target_row, 0)
        self.loading = False
        self._load_row(target_row)

    def _select_row_for_path(self, path: str | None) -> None:
        row = next(
            (index for index, info in enumerate(self.file_infos) if info.path == path),
            -1,
        )
        self.loading = True
        if row >= 0:
            self.file_table.setCurrentCell(row, 0)
        self.loading = False

    def _on_text_changed(self) -> None:
        if self.loading or self.current_document is None:
            return
        is_dirty = self.editor.toPlainText() != self.current_document.text
        self._set_dirty(is_dirty)
        if is_dirty:
            self._set_feedback("有未保存的修改", "warning")
        else:
            self._set_feedback("", "muted")

    def _load_config_panel(self, text: str, path: str) -> None:
        suffix = Path(path).suffix.casefold()
        if suffix not in VISUAL_CONFIG_SUFFIXES:
            self.config_panel.clear()
            self.view_tabs.setTabEnabled(0, False)
            self.view_tabs.setCurrentIndex(1)
            return
        schema = self._schema_for_path(path)
        self.config_panel.load_text(text, schema)
        available = self.config_panel.entry_count > 0
        self.view_tabs.setTabEnabled(0, available)
        self.view_tabs.setTabText(
            0,
            f"可视化配置 ({self.config_panel.entry_count})"
            if available
            else "可视化配置（不可用）",
        )
        self.view_tabs.setCurrentIndex(0 if available else 1)

    def _on_view_tab_changed(self, index: int) -> None:
        if index == 0 and self.current_document is not None:
            schema = (
                self._schema_for_path(self.current_path)
                if self.current_path is not None
                else None
            )
            self.config_panel.load_text(self.editor.toPlainText(), schema)

    def _on_config_panel_changed(self, new_text: str) -> None:
        if self.loading or self.current_document is None:
            return
        self.panel_syncing = True
        try:
            self.editor.setPlainText(new_text)
        finally:
            self.panel_syncing = False

    def _set_dirty(self, dirty: bool) -> None:
        self.dirty = dirty
        editable = self.current_document is not None and self.current_document.info.editable
        self.save_button.setEnabled(dirty and editable)
        self.dirty_badge.setVisible(dirty)

    def _apply_file_filter(self, *_args) -> None:
        search = self.file_search_input.text().strip().casefold()
        status = str(self.file_status_filter.currentData())
        visible_count = 0
        for row, info in enumerate(self.file_infos):
            search_matches = not search or search in info.path.casefold()
            status_matches = {
                "all": True,
                "modified": info.modified,
                "readonly": not info.editable,
                "missing": not info.exists,
            }.get(status, True)
            visible = search_matches and status_matches
            self.file_table.setRowHidden(row, not visible)
            if visible:
                visible_count += 1
        if self.file_infos:
            self.file_count_label.setText(
                f"显示 {visible_count} / {len(self.file_infos)} 个文件"
            )

    def _set_feedback(self, message: str, level: str) -> None:
        colors = {
            "ok": COLOR_OK,
            "warning": COLOR_WARN,
            "danger": COLOR_DANGER,
            "muted": COLOR_MUTED,
        }
        self.feedback.setStyleSheet(f"color: {colors.get(level, COLOR_MUTED)};")
        self.feedback.setText(message)

    def _refresh_plugin_metadata(self, ledger: dict) -> None:
        registry = build_plugin_registry(self.environment, ledger)
        self.plugin_descriptor = registry.by_pack_id(self.pack_id)

    def _schema_for_path(self, path: str | None) -> PluginConfigSchema | None:
        if path is None or self.plugin_descriptor is None:
            return None
        config = self.plugin_descriptor.config_for(path)
        return config.schema if config is not None else None

    def _confirm_unsaved_changes(self) -> bool:
        if not self.dirty or self.current_document is None:
            return True
        answer = QMessageBox.question(
            self,
            "有未保存的修改",
            f"是否保存对 {self.current_path} 的修改？",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        if answer == QMessageBox.StandardButton.Yes:
            return self._save_current()
        self._set_dirty(False)
        return True

    def _save_current(self) -> bool:
        if self.current_document is None or self.current_path is None:
            return False
        path = self.current_path
        try:
            saved = save_pack_text_file(
                self.environment,
                self.pack_id,
                path,
                self.editor.toPlainText(),
                process_checker=self.process_checker,
            )
        except PackInstallError as exc:
            self._set_feedback(f"保存失败：{exc}", "danger")
            return False
        self.changed.emit()
        self._set_dirty(False)
        self._reload_files(select_path=saved.path, clear_feedback=False)
        self._set_feedback(f"已保存：{saved.path}", "ok")
        return True

    def _reload_current(self) -> None:
        if self.current_path is None:
            return
        if self.dirty and not self._confirm_unsaved_changes():
            return
        self._reload_files(select_path=self.current_path)
        self._set_feedback(f"已重新载入：{self.current_path}", "ok")

    def _restore_current(self) -> None:
        if self.current_path is None:
            return
        if self.dirty:
            answer = QMessageBox.question(
                self,
                "还原原始版本",
                "还原会丢弃当前未保存的修改，是否继续？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        answer = QMessageBox.question(
            self,
            "还原原始版本",
            f"将 {self.current_path} 还原为首次修改前的内容？当前内容仍会保留历史备份。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        path = self.current_path
        try:
            restored = restore_pack_file_original(
                self.environment,
                self.pack_id,
                path,
                process_checker=self.process_checker,
            )
        except PackInstallError as exc:
            self._set_feedback(f"还原失败：{exc}", "danger")
            return
        self.changed.emit()
        self._set_dirty(False)
        self._reload_files(select_path=restored.path, clear_feedback=False)
        self._set_feedback(f"已还原原始版本：{restored.path}", "ok")

    def reject(self) -> None:
        if self._confirm_unsaved_changes():
            super().reject()

    def closeEvent(self, event) -> None:
        if self._confirm_unsaved_changes():
            event.accept()
        else:
            event.ignore()
