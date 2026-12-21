from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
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

from er_mod_manager.services.plugins import PluginDescriptor, PluginRegistry
from er_mod_manager.ui.icons import lucide_qicon
from er_mod_manager.ui.table_models import COLOR_DANGER, COLOR_MUTED
from er_mod_manager.ui.widgets import MetricItem


class DisabledPluginsPage(QWidget):
    enableRequested = Signal(str)
    deleteRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._environment_ready = False
        self._busy = False
        self._disabled: tuple[PluginDescriptor, ...] = ()
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        metrics = QHBoxLayout()
        metrics.setSpacing(10)
        self.metric_disabled = MetricItem("停用插件")
        self.metric_deletable = MetricItem("可安全删除")
        self.metric_configs = MetricItem("含配置文件")
        for metric in (
            self.metric_disabled,
            self.metric_deletable,
            self.metric_configs,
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
        self.search_input.setPlaceholderText("搜索已停用插件、ID、版本或来源")
        self.search_input.setClearButtonEnabled(True)
        toolbar_layout.addWidget(self.search_input, 1)
        self.count_label = QLabel("0 个已停用")
        self.count_label.setObjectName("muted")
        self.count_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        toolbar_layout.addWidget(self.count_label)
        layout.addWidget(toolbar)

        self.table = QTableWidget(0, 6)
        self.table.setObjectName("dataTable")
        self.table.setHorizontalHeaderLabels(
            ["状态", "插件", "版本 / 协议", "配置", "来源", "操作"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 92)
        self.table.setColumnWidth(2, 152)
        self.table.setColumnWidth(3, 104)
        self.table.setColumnWidth(4, 230)
        self.table.setColumnWidth(5, 128)
        layout.addWidget(self.table, 1)

        self.search_input.textChanged.connect(self._apply_filter)

    def set_registry(self, registry: PluginRegistry) -> None:
        self._disabled = tuple(
            sorted(
                (plugin for plugin in registry.plugins if not plugin.enabled),
                key=lambda plugin: (
                    plugin.name.casefold(),
                    plugin.pack_id.casefold(),
                ),
            )
        )
        self._update_metrics()
        self._populate()

    def clear(self) -> None:
        self._disabled = ()
        self._update_metrics()
        self._populate()

    def set_environment_ready(self, ready: bool) -> None:
        self._environment_ready = ready
        self._populate()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._populate()

    def descriptor(self, pack_id: str) -> PluginDescriptor | None:
        return next(
            (
                descriptor
                for descriptor in self._disabled
                if descriptor.pack_id == pack_id
            ),
            None,
        )

    def _update_metrics(self) -> None:
        count = len(self._disabled)
        configs = sum(
            1 for descriptor in self._disabled if descriptor.config_files
        )
        self.metric_disabled.set_value(count)
        self.metric_deletable.set_value(count)
        self.metric_configs.set_value(configs)

    def _matching_descriptors(self) -> tuple[PluginDescriptor, ...]:
        query = self.search_input.text().strip().casefold()
        if not query:
            return self._disabled
        matches: list[PluginDescriptor] = []
        for descriptor in self._disabled:
            haystack = "\n".join(
                (
                    descriptor.name,
                    descriptor.pack_id,
                    descriptor.version,
                    descriptor.source_file or "",
                    descriptor.activation_id,
                    " ".join(item.path for item in descriptor.config_files),
                    " ".join(item.code for item in descriptor.diagnostics),
                )
            ).casefold()
            if query in haystack:
                matches.append(descriptor)
        return tuple(matches)

    def _apply_filter(self, *_args) -> None:
        self._populate()

    def _populate(self) -> None:
        descriptors = self._matching_descriptors()
        self.table.setRowCount(0)
        for descriptor in descriptors:
            self._append_row(descriptor)
        total = len(self._disabled)
        shown = len(descriptors)
        suffix = f" · 显示 {shown}" if shown != total else ""
        self.count_label.setText(f"{total} 个已停用{suffix}")

    def _append_row(self, descriptor: PluginDescriptor) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)

        status_item = QTableWidgetItem("异常" if descriptor.has_errors else "已停用")
        status_item.setForeground(
            QColor(COLOR_DANGER if descriptor.has_errors else COLOR_MUTED)
        )
        status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(row, 0, status_item)

        name_item = QTableWidgetItem(descriptor.name)
        name_item.setToolTip(f"{descriptor.name}\n{descriptor.pack_id}")
        self.table.setItem(row, 1, name_item)

        version_item = QTableWidgetItem(
            f"{descriptor.version} · {self._plugin_kind(descriptor)}"
        )
        version_item.setForeground(QColor(COLOR_MUTED))
        self.table.setItem(row, 2, version_item)

        config_item = QTableWidgetItem(self._config_summary(descriptor))
        config_item.setForeground(QColor(COLOR_MUTED))
        self.table.setItem(row, 3, config_item)

        source_item = QTableWidgetItem(descriptor.source_file or "-")
        source_item.setForeground(QColor(COLOR_MUTED))
        source_item.setToolTip(descriptor.source_file or "-")
        self.table.setItem(row, 4, source_item)

        self.table.setCellWidget(
            row,
            5,
            self._row_actions(descriptor),
        )

    def _row_actions(self, descriptor: PluginDescriptor) -> QWidget:
        host = QFrame()
        host.setObjectName("rowActions")
        layout = QHBoxLayout(host)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(4)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        enable_button = QPushButton("启用")
        enable_button.setObjectName("secondaryButton")
        enable_button.setIcon(
            lucide_qicon(
                "power",
                size=15,
                color="#b8c3d0",
                active_color="#f3f6fa",
                selected_color="#ffffff",
            )
        )
        enable_button.setIconSize(QSize(15, 15))
        enable_button.setMinimumWidth(74)
        enable_button.setToolTip("重新启用该插件")
        enable_button.setCursor(Qt.CursorShape.PointingHandCursor)
        enable_button.setEnabled(self._environment_ready and not self._busy)
        enable_button.clicked.connect(
            lambda _checked=False, pack_id=descriptor.pack_id: (
                self.enableRequested.emit(pack_id)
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
        delete_button.setAccessibleName(f"删除 {descriptor.name}")
        delete_button.setToolTip("永久删除该停用插件")
        delete_button.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_button.setEnabled(self._environment_ready and not self._busy)
        delete_button.clicked.connect(
            lambda _checked=False, pack_id=descriptor.pack_id: (
                self._confirm_and_request_delete(pack_id)
            )
        )

        layout.addWidget(enable_button)
        layout.addWidget(delete_button)
        return host

    def _confirm_and_request_delete(self, pack_id: str) -> None:
        descriptor = self.descriptor(pack_id)
        if descriptor is None or not self._confirm_delete(descriptor):
            return
        self.deleteRequested.emit(pack_id)

    def _confirm_delete(self, descriptor: PluginDescriptor) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("删除停用插件")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"永久删除“{descriptor.name}”？")
        box.setInformativeText(
            "将删除停用区插件文件和安装账本记录，并重建加载链。\n"
            "输入归档和备份文件会保留。\n\n"
            f"插件 ID：{descriptor.pack_id}\n"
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

    @staticmethod
    def _plugin_kind(descriptor: PluginDescriptor) -> str:
        if descriptor.status == "legacy":
            return "传统"
        if descriptor.status == "invalid":
            return "清单异常"
        return "v2 核心" if descriptor.activation_kind == "core" else "v2 模块"

    @staticmethod
    def _config_summary(descriptor: PluginDescriptor) -> str:
        if not descriptor.config_files:
            return "无配置"
        schema = "Schema" if descriptor.schema_ready else "缺 Schema"
        return f"{descriptor.config_count} 项 · {schema}"
