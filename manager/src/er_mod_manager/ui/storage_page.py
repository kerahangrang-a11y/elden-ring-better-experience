from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from er_mod_manager.services.managed_storage import (
    KIND_LABELS,
    StorageInventory,
    StorageItem,
    format_storage_size,
)
from er_mod_manager.ui.icons import lucide_qicon
from er_mod_manager.ui.table_models import COLOR_MUTED, COLOR_OK, COLOR_WARN
from er_mod_manager.ui.widgets import MetricItem


class StoragePage(QWidget):
    deleteRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._environment_ready = False
        self._busy = False
        self._inventory = StorageInventory()
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        metrics = QHBoxLayout()
        metrics.setSpacing(10)
        self.metric_total = MetricItem("受管项目")
        self.metric_reclaimable = MetricItem("可清理")
        self.metric_in_use = MetricItem("仍在使用")
        self.metric_size = MetricItem("占用空间")
        for metric in (
            self.metric_total,
            self.metric_reclaimable,
            self.metric_in_use,
            self.metric_size,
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
        toolbar_layout.setContentsMargins(12, 8, 12, 8)
        toolbar_layout.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索名称、路径、插件或类别")
        self.search_input.setClearButtonEnabled(True)
        toolbar_layout.addWidget(self.search_input, 1)

        self.kind_filter = QComboBox()
        self.kind_filter.addItem("全部类别", "")
        for kind, label in KIND_LABELS.items():
            self.kind_filter.addItem(label, kind)
        self.kind_filter.setMinimumWidth(132)
        toolbar_layout.addWidget(self.kind_filter)

        self.status_filter = QComboBox()
        self.status_filter.addItem("全部状态", "all")
        self.status_filter.addItem("可清理", "available")
        self.status_filter.addItem("使用中", "in_use")
        self.status_filter.setMinimumWidth(116)
        toolbar_layout.addWidget(self.status_filter)

        self.count_label = QLabel("0 项")
        self.count_label.setObjectName("muted")
        self.count_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        toolbar_layout.addWidget(self.count_label)
        layout.addWidget(toolbar)

        self.table = QTableWidget(0, 7)
        self.table.setObjectName("dataTable")
        self.table.setHorizontalHeaderLabels(
            ["类别", "项目", "关联插件 / 来源", "状态", "占用", "修改时间", "操作"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 104)
        self.table.setColumnWidth(2, 190)
        self.table.setColumnWidth(3, 88)
        self.table.setColumnWidth(4, 92)
        self.table.setColumnWidth(5, 142)
        self.table.setColumnWidth(6, 86)
        layout.addWidget(self.table, 1)

        self.search_input.textChanged.connect(self._apply_filter)
        self.kind_filter.currentIndexChanged.connect(self._apply_filter)
        self.status_filter.currentIndexChanged.connect(self._apply_filter)

    def set_inventory(self, inventory: StorageInventory) -> None:
        self._inventory = inventory
        self._update_metrics()
        self._populate()

    def clear(self) -> None:
        self._inventory = StorageInventory()
        self._update_metrics()
        self._populate()

    def set_environment_ready(self, ready: bool) -> None:
        self._environment_ready = ready
        self._populate()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._populate()

    def item(self, item_id: str) -> StorageItem | None:
        return self._inventory.by_id(item_id)

    def _update_metrics(self) -> None:
        self.metric_total.set_value(self._inventory.total_count)
        self.metric_reclaimable.set_value(self._inventory.reclaimable_count)
        self.metric_in_use.set_value(self._inventory.in_use_count)
        self.metric_size.set_value(
            format_storage_size(self._inventory.total_size_bytes)
        )

    def _matching_items(self) -> tuple[StorageItem, ...]:
        query = self.search_input.text().strip().casefold()
        kind = str(self.kind_filter.currentData() or "")
        status = str(self.status_filter.currentData() or "all")
        matches: list[StorageItem] = []
        for item in self._inventory.items:
            if kind and item.kind != kind:
                continue
            if status == "available" and not item.deletable:
                continue
            if status == "in_use" and not item.in_use:
                continue
            haystack = "\n".join(
                (
                    item.name,
                    item.kind_label,
                    item.relative_path,
                    item.source_label,
                    item.pack_id or "",
                    item.protection_reason or "",
                )
            ).casefold()
            if query and query not in haystack:
                continue
            matches.append(item)
        return tuple(matches)

    def _apply_filter(self, *_args) -> None:
        self._populate()

    def _populate(self) -> None:
        items = self._matching_items()
        self.table.setRowCount(0)
        for item in items:
            self._append_row(item)
        total = self._inventory.total_count
        shown = len(items)
        suffix = f" · 显示 {shown}" if shown != total else ""
        self.count_label.setText(f"{total} 项{suffix}")

    def _append_row(self, item: StorageItem) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)

        kind_item = QTableWidgetItem(item.kind_label)
        kind_item.setForeground(QColor(COLOR_MUTED))
        self.table.setItem(row, 0, kind_item)

        name_item = QTableWidgetItem(item.name)
        name_item.setToolTip(str(item.path))
        self.table.setItem(row, 1, name_item)

        source_item = QTableWidgetItem(item.source_label)
        source_item.setForeground(QColor(COLOR_MUTED))
        source_item.setToolTip(item.source_label)
        self.table.setItem(row, 2, source_item)

        status_item = QTableWidgetItem(item.status_label)
        status_item.setForeground(
            QColor(COLOR_WARN if item.in_use else COLOR_OK)
        )
        status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if item.protection_reason:
            status_item.setToolTip(item.protection_reason)
        self.table.setItem(row, 3, status_item)

        size_item = QTableWidgetItem(format_storage_size(item.size_bytes))
        size_item.setForeground(QColor(COLOR_MUTED))
        size_item.setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.table.setItem(row, 4, size_item)

        modified_item = QTableWidgetItem(
            item.modified_at.astimezone().strftime("%Y-%m-%d %H:%M")
        )
        modified_item.setForeground(QColor(COLOR_MUTED))
        self.table.setItem(row, 5, modified_item)

        self.table.setCellWidget(row, 6, self._row_actions(item))

    def _row_actions(self, item: StorageItem) -> QWidget:
        host = QFrame()
        host.setObjectName("rowActions")
        layout = QHBoxLayout(host)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(4)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        reveal_button = QPushButton()
        reveal_button.setObjectName("iconButton")
        reveal_button.setIcon(
            lucide_qicon(
                "folder-open",
                size=16,
                color="#aeb9c7",
                active_color="#f1f5f9",
            )
        )
        reveal_button.setIconSize(QSize(16, 16))
        reveal_button.setFixedSize(32, 32)
        reveal_button.setAccessibleName(f"打开 {item.name} 所在位置")
        reveal_button.setToolTip("打开所在位置")
        reveal_button.setCursor(Qt.CursorShape.PointingHandCursor)
        reveal_button.clicked.connect(
            lambda _checked=False, item_id=item.item_id: self._open_location(
                item_id
            )
        )

        delete_button = QPushButton()
        delete_button.setObjectName("iconDangerButton")
        delete_button.setIcon(
            lucide_qicon(
                "trash",
                size=16,
                color="#e38c94",
                active_color="#ffd4d7",
                selected_color="#ffd4d7",
            )
        )
        delete_button.setIconSize(QSize(16, 16))
        delete_button.setFixedSize(32, 32)
        delete_button.setAccessibleName(f"清理 {item.name}")
        delete_button.setToolTip(
            item.protection_reason
            or "删除该归档或备份项目"
        )
        delete_button.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_button.setEnabled(
            self._environment_ready and not self._busy and item.deletable
        )
        delete_button.clicked.connect(
            lambda _checked=False, item_id=item.item_id: (
                self._confirm_and_request_delete(item_id)
            )
        )

        layout.addWidget(reveal_button)
        layout.addWidget(delete_button)
        return host

    def _open_location(self, item_id: str) -> None:
        item = self.item(item_id)
        if item is None:
            return
        target = item.path if item.path.is_dir() else item.path.parent
        if target.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _confirm_and_request_delete(self, item_id: str) -> None:
        item = self.item(item_id)
        if item is None or not item.deletable:
            return
        if not self._confirm_delete(item):
            return
        self.deleteRequested.emit(item_id)

    def _confirm_delete(self, item: StorageItem) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("清理归档或备份")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"删除{item.kind_label}“{item.name}”？")
        manifest_note = (
            "两份路径清单中的对应记录会同步更新。"
            if item.kind in {"input_archive", "input_extracted"}
            else "不会修改路径清单。"
        )
        box.setInformativeText(
            "只删除这个独立项目，不会改动已安装插件、游戏文件或安装账本。\n"
            f"{manifest_note}\n\n"
            f"位置：{item.path}\n"
            f"占用：{format_storage_size(item.size_bytes)}\n"
            "此操作不可撤销。"
        )
        delete_button = box.addButton(
            "删除",
            QMessageBox.ButtonRole.DestructiveRole,
        )
        cancel_button = box.addButton(
            "取消",
            QMessageBox.ButtonRole.RejectRole,
        )
        box.setDefaultButton(cancel_button)
        box.exec()
        return box.clickedButton() is delete_button
