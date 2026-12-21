from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from er_mod_manager.services.launch_entries import (
    STATUS_LINKED_AUTO,
    STATUS_LINKED_BOTH,
    STATUS_LINKED_MANUAL,
    STATUS_MISSING,
    LaunchEntry,
    LaunchEntrySnapshot,
)
from er_mod_manager.ui.icons import lucide_qicon
from er_mod_manager.ui.table_models import COLOR_DANGER, COLOR_MUTED, COLOR_OK, COLOR_WARN
from er_mod_manager.ui.widgets import MetricItem


class LaunchEntryTable(QTableWidget):
    """Launch-entry table that accepts local .cmd and .bat files dragged from Explorer."""

    pathsDropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, 4, parent)
        self.setAcceptDrops(True)

    @staticmethod
    def _entry_paths(mime_data) -> list[str]:
        if mime_data is None or not mime_data.hasUrls():
            return []
        paths: list[str] = []
        for url in mime_data.urls():
            if not url.isLocalFile():
                continue
            local_path = url.toLocalFile()
            if Path(local_path).suffix.casefold() in {".cmd", ".bat"}:
                paths.append(local_path)
        return paths

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._entry_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if self._entry_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = self._entry_paths(event.mimeData())
        if paths:
            self.pathsDropped.emit(paths)
            event.acceptProposedAction()
            return
        event.ignore()


class LaunchEntriesPage(QWidget):
    manualEntryRequested = Signal(str)
    manualEntryRemovalRequested = Signal(str)
    runEntryRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._launch_entries: LaunchEntrySnapshot | None = None
        self._busy = False
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        metrics = QHBoxLayout()
        metrics.setSpacing(10)
        self.metric_launch_entries = MetricItem("已接入入口", "0 / 0")
        self.metric_auto_entries = MetricItem("自动识别")
        self.metric_manual_entries = MetricItem("人工登记")
        self.metric_unrecognized_entries = MetricItem("待人工确认")
        for metric in (
            self.metric_launch_entries,
            self.metric_auto_entries,
            self.metric_manual_entries,
            self.metric_unrecognized_entries,
        ):
            metric.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Fixed,
            )
            metrics.addWidget(metric, 1)
        layout.addLayout(metrics)

        toolbar = QFrame()
        toolbar.setObjectName("toolbar")
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(10, 8, 10, 8)
        toolbar_layout.setSpacing(8)

        self.run_entry_button = self._make_button(
            "运行所选入口",
            "primaryButton",
            "play",
            "运行当前选中的已接入启动入口",
            primary=True,
        )
        self.choose_entry_button = self._make_button(
            "选择入口文件",
            "secondaryButton",
            "folder-open",
            "选择一个现有 .cmd 或 .bat 文件并人工接入",
        )
        self.remove_manual_button = self._make_button(
            "移除人工",
            "dangerButton",
            "link-broken",
            "移除当前选中的人工登记，不会删除磁盘文件",
        )
        self.selection_summary = QLabel("未选择入口")
        self.selection_summary.setObjectName("selectionSummary")
        self.selection_summary.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        toolbar_layout.addWidget(self.run_entry_button)
        toolbar_layout.addWidget(self.choose_entry_button)
        toolbar_layout.addWidget(self.remove_manual_button)
        toolbar_layout.addStretch(1)
        toolbar_layout.addWidget(self.selection_summary)
        layout.addWidget(toolbar)

        self.launch_table = LaunchEntryTable()
        self.launch_table.setObjectName("dataTable")
        self.launch_table.setHorizontalHeaderLabels(["状态", "来源", "入口", "文件路径"])
        self._configure_table(self.launch_table)
        header = self.launch_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.launch_table.setColumnWidth(0, 104)
        self.launch_table.setColumnWidth(1, 118)
        self.launch_table.setColumnWidth(2, 210)
        self.launch_table.setToolTip(
            "可拖入一个或多个 .cmd 或 .bat 文件以人工接入启动入口"
        )
        layout.addWidget(self.launch_table, 1)

        self.choose_entry_button.clicked.connect(self._choose_entry_file)
        self.run_entry_button.clicked.connect(self._emit_run_selected)
        self.remove_manual_button.clicked.connect(self._emit_remove_selected)
        self.launch_table.pathsDropped.connect(self._on_paths_dropped)
        self.launch_table.itemSelectionChanged.connect(self._update_launch_buttons)
        self._update_launch_buttons()

    def _make_button(
        self,
        text: str,
        object_name: str,
        icon_name: str,
        tooltip: str,
        *,
        primary: bool = False,
    ) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(object_name)
        button.setIcon(
            lucide_qicon(
                icon_name,
                size=16,
                color="#071d1a" if primary else "#b8c3d0",
                active_color="#071d1a" if primary else "#f3f6fa",
                selected_color="#071d1a" if primary else "#ffffff",
            )
        )
        button.setIconSize(QSize(16, 16))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(tooltip)
        return button

    @staticmethod
    def _configure_table(table: QTableWidget) -> None:
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(40)
        table.horizontalHeader().setHighlightSections(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.setWordWrap(False)

    def set_launch_entries(self, snapshot: LaunchEntrySnapshot | None) -> None:
        selected = self.selected_launch_entry()
        selected_path = str(selected.path) if selected is not None else None
        self._launch_entries = snapshot
        self.launch_table.setRowCount(0)
        if snapshot is None:
            self.metric_launch_entries.set_value("0 / 0")
            self.metric_auto_entries.set_value(0)
            self.metric_manual_entries.set_value(0)
            self.metric_unrecognized_entries.set_value(0)
            self._update_launch_buttons()
            return

        for entry in snapshot.entries:
            self._append_launch_entry_row(entry)
        auto_count = sum(1 for entry in snapshot.entries if entry.auto_recognized)
        manual_count = sum(1 for entry in snapshot.entries if entry.manual_registered)
        self.metric_launch_entries.set_value(
            f"{snapshot.linked_count} / {snapshot.total_count}"
        )
        self.metric_auto_entries.set_value(auto_count)
        self.metric_manual_entries.set_value(manual_count)
        self.metric_unrecognized_entries.set_value(snapshot.unrecognized_count)
        if selected_path is not None:
            for row in range(self.launch_table.rowCount()):
                path_item = self.launch_table.item(row, 3)
                if path_item is not None and path_item.text() == selected_path:
                    self.launch_table.selectRow(row)
                    break
        self._update_launch_buttons()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._update_launch_buttons()

    def selected_launch_entry(self) -> LaunchEntry | None:
        if self._launch_entries is None:
            return None
        row = self.launch_table.currentRow()
        if row < 0:
            return None
        path_item = self.launch_table.item(row, 3)
        if path_item is None:
            return None
        raw_path = path_item.data(Qt.ItemDataRole.UserRole)
        if not raw_path:
            return None
        return self._launch_entries.entry_for(str(raw_path))

    def _update_launch_buttons(self) -> None:
        snapshot = self._launch_entries
        entry = self.selected_launch_entry()
        has_snapshot = snapshot is not None
        self.choose_entry_button.setEnabled(not self._busy and has_snapshot)
        self.run_entry_button.setEnabled(
            not self._busy
            and entry is not None
            and entry.linked
            and entry.exists
        )
        self.remove_manual_button.setEnabled(
            not self._busy
            and entry is not None
            and entry.manual_registered
        )
        if entry is None:
            self.selection_summary.setText("未选择入口")
            self.selection_summary.setToolTip("")
        else:
            self.selection_summary.setText(entry.label)
            self.selection_summary.setToolTip(
                f"{entry.name}\n{entry.path}\n{entry.reason}"
            )

    def _choose_entry_file(self) -> None:
        initial_dir = (
            str(self._launch_entries.workspace_dir)
            if self._launch_entries is not None
            else ""
        )
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "选择启动入口",
            initial_dir,
            "启动入口 (*.cmd *.bat);;所有文件 (*)",
        )
        if selected:
            self.manualEntryRequested.emit(selected)

    def _on_paths_dropped(self, paths: list[str]) -> None:
        for path in paths:
            if Path(path).suffix.casefold() in {".cmd", ".bat"}:
                self.manualEntryRequested.emit(path)

    def _emit_run_selected(self) -> None:
        entry = self.selected_launch_entry()
        if entry is not None and entry.linked and entry.exists:
            self.runEntryRequested.emit(str(entry.path))

    def _emit_remove_selected(self) -> None:
        entry = self.selected_launch_entry()
        if entry is not None and entry.manual_registered:
            self.manualEntryRemovalRequested.emit(str(entry.path))

    def _append_launch_entry_row(self, entry: LaunchEntry) -> None:
        row = self.launch_table.rowCount()
        self.launch_table.insertRow(row)
        color = {
            STATUS_LINKED_AUTO: COLOR_OK,
            STATUS_LINKED_MANUAL: COLOR_OK,
            STATUS_LINKED_BOTH: COLOR_OK,
            STATUS_MISSING: COLOR_DANGER,
        }.get(entry.status, COLOR_WARN)
        status_item = QTableWidgetItem(entry.status_label)
        status_item.setForeground(QColor(color))
        status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        status_item.setToolTip(entry.reason)

        source_item = QTableWidgetItem(entry.source_label)
        source_item.setToolTip(entry.reason)

        label_item = QTableWidgetItem(entry.label)
        label_item.setToolTip(f"{entry.name}\n{entry.reason}")

        path_text = str(entry.path)
        path_item = QTableWidgetItem(path_text)
        path_item.setData(Qt.ItemDataRole.UserRole, str(entry.path))
        path_item.setToolTip(path_text)
        path_item.setForeground(QColor(COLOR_MUTED))

        self.launch_table.setItem(row, 0, status_item)
        self.launch_table.setItem(row, 1, source_item)
        self.launch_table.setItem(row, 2, label_item)
        self.launch_table.setItem(row, 3, path_item)
