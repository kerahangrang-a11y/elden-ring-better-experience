from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.plugins import PluginRegistry
from er_mod_manager.ui.table_models import COLOR_DANGER, COLOR_MUTED, COLOR_OK, COLOR_WARN
from er_mod_manager.ui.widgets import MetricItem


class DiagnosticsPage(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        metrics = QHBoxLayout()
        metrics.setSpacing(8)
        self.metric_environment = MetricItem("路径就绪")
        self.metric_profiles = MetricItem("Profile")
        self.metric_diagnostics = MetricItem("插件诊断")
        for metric in (
            self.metric_environment,
            self.metric_profiles,
            self.metric_diagnostics,
        ):
            metric.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Fixed,
            )
            metrics.addWidget(metric, 1)
        layout.addLayout(metrics)

        environment_title = QLabel("环境与路径")
        environment_title.setObjectName("sectionHeader")
        layout.addWidget(environment_title)
        self.environment_table = QTableWidget(0, 3)
        self.environment_table.setObjectName("diagnosticsTable")
        self.environment_table.setHorizontalHeaderLabels(["状态", "项目", "路径"])
        self._configure_table(self.environment_table)
        environment_header = self.environment_table.horizontalHeader()
        environment_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        environment_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        environment_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.environment_table.setColumnWidth(0, 96)
        self.environment_table.setColumnWidth(1, 150)
        layout.addWidget(self.environment_table, 1)

        diagnostics_title = QLabel("插件诊断")
        diagnostics_title.setObjectName("sectionHeader")
        layout.addWidget(diagnostics_title)
        self.plugin_table = QTableWidget(0, 4)
        self.plugin_table.setObjectName("diagnosticsTable")
        self.plugin_table.setHorizontalHeaderLabels(["级别", "插件", "代码", "说明"])
        self._configure_table(self.plugin_table)
        plugin_header = self.plugin_table.horizontalHeader()
        plugin_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        plugin_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        plugin_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        plugin_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.plugin_table.setColumnWidth(0, 82)
        self.plugin_table.setColumnWidth(1, 210)
        self.plugin_table.setColumnWidth(2, 180)
        layout.addWidget(self.plugin_table, 2)

    @staticmethod
    def _configure_table(table: QTableWidget) -> None:
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(36)
        table.horizontalHeader().setHighlightSections(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.setWordWrap(False)

    def set_state(
        self,
        environment: EnvironmentSnapshot | None,
        registry: PluginRegistry | None,
    ) -> None:
        self.environment_table.setRowCount(0)
        ready_count = 0
        if environment is None:
            self._append_environment_row("未加载", "管理器配置", "", COLOR_DANGER)
            self.metric_environment.set_value("0 / 0")
            self.metric_profiles.set_value(0)
        else:
            statuses = environment.path_statuses
            for status in statuses:
                if status.exists:
                    ready_count += 1
                    state = "就绪"
                    color = COLOR_OK
                elif status.required:
                    state = "缺失"
                    color = COLOR_DANGER
                else:
                    state = "待生成"
                    color = COLOR_WARN
                self._append_environment_row(state, status.label, str(status.path), color)
            self.metric_environment.set_value(f"{ready_count} / {len(statuses)}")
            self.metric_profiles.set_value(environment.profile_count)

        self.plugin_table.setRowCount(0)
        diagnostic_count = 0
        if registry is not None:
            for descriptor in registry.plugins:
                for diagnostic in descriptor.diagnostics:
                    diagnostic_count += 1
                    color = {
                        "error": COLOR_DANGER,
                        "warning": COLOR_WARN,
                        "info": COLOR_MUTED,
                    }.get(diagnostic.severity, COLOR_MUTED)
                    self._append_diagnostic_row(
                        diagnostic.severity.upper(),
                        descriptor.name,
                        diagnostic.code,
                        diagnostic.message,
                        color,
                    )
        if self.plugin_table.rowCount() == 0:
            self._append_diagnostic_row(
                "正常",
                "-",
                "diagnostics.clear",
                "未发现插件诊断问题",
                COLOR_OK,
            )
        self.metric_diagnostics.set_value(diagnostic_count)

    def _append_environment_row(
        self,
        state: str,
        label: str,
        path: str,
        color: str,
    ) -> None:
        row = self.environment_table.rowCount()
        self.environment_table.insertRow(row)
        state_item = QTableWidgetItem(state)
        state_item.setForeground(QColor(color))
        state_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        label_item = QTableWidgetItem(label)
        path_item = QTableWidgetItem(path)
        path_item.setToolTip(path)
        path_item.setForeground(QColor(COLOR_MUTED))
        self.environment_table.setItem(row, 0, state_item)
        self.environment_table.setItem(row, 1, label_item)
        self.environment_table.setItem(row, 2, path_item)

    def _append_diagnostic_row(
        self,
        level: str,
        plugin: str,
        code: str,
        message: str,
        color: str,
    ) -> None:
        row = self.plugin_table.rowCount()
        self.plugin_table.insertRow(row)
        level_item = QTableWidgetItem(level)
        level_item.setForeground(QColor(color))
        level_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        plugin_item = QTableWidgetItem(plugin)
        code_item = QTableWidgetItem(code)
        code_item.setForeground(QColor(COLOR_MUTED))
        message_item = QTableWidgetItem(message)
        message_item.setToolTip(message)
        self.plugin_table.setItem(row, 0, level_item)
        self.plugin_table.setItem(row, 1, plugin_item)
        self.plugin_table.setItem(row, 2, code_item)
        self.plugin_table.setItem(row, 3, message_item)
