from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.experience_coop import ExperienceCoopSnapshot
from er_mod_manager.services.plugins import PluginRegistry
from er_mod_manager.ui.icons import lucide_qicon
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
        self.metric_coop = MetricItem("联机兼容", "未检查")
        for metric in (
            self.metric_environment,
            self.metric_profiles,
            self.metric_diagnostics,
            self.metric_coop,
        ):
            metric.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Fixed,
            )
            metrics.addWidget(metric, 1)
        layout.addLayout(metrics)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("diagnosticsTabs")

        environment_tab = QWidget()
        environment_layout = QVBoxLayout(environment_tab)
        environment_layout.setContentsMargins(0, 8, 0, 0)
        environment_layout.setSpacing(10)

        environment_title = QLabel("环境与路径")
        environment_title.setObjectName("sectionHeader")
        environment_layout.addWidget(environment_title)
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
        environment_layout.addWidget(self.environment_table, 1)

        diagnostics_title = QLabel("插件诊断")
        diagnostics_title.setObjectName("sectionHeader")
        environment_layout.addWidget(diagnostics_title)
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
        environment_layout.addWidget(self.plugin_table, 2)
        self.tabs.addTab(environment_tab, "环境与插件")

        coop_tab = QWidget()
        coop_layout = QVBoxLayout(coop_tab)
        coop_layout.setContentsMargins(0, 8, 0, 0)
        coop_layout.setSpacing(10)

        self.coop_status_label = QLabel("联机信息尚未加载")
        self.coop_status_label.setObjectName("muted")
        coop_layout.addWidget(self.coop_status_label)

        fingerprint_row = QHBoxLayout()
        fingerprint_label = QLabel("网络兼容指纹")
        fingerprint_label.setObjectName("sectionLabel")
        fingerprint_row.addWidget(fingerprint_label)
        self.fingerprint_field = QLineEdit()
        self.fingerprint_field.setObjectName("fingerprintField")
        self.fingerprint_field.setReadOnly(True)
        self.fingerprint_field.setPlaceholderText("尚未计算")
        fingerprint_row.addWidget(self.fingerprint_field, 1)
        self.copy_fingerprint_button = QPushButton()
        self.copy_fingerprint_button.setObjectName("secondaryButton")
        self.copy_fingerprint_button.setIcon(lucide_qicon("copy", size=16))
        self.copy_fingerprint_button.setIconSize(QSize(16, 16))
        self.copy_fingerprint_button.setToolTip("复制网络兼容指纹")
        self.copy_fingerprint_button.setAccessibleName("复制网络兼容指纹")
        self.copy_fingerprint_button.setEnabled(False)
        self.copy_fingerprint_button.clicked.connect(self._copy_fingerprint)
        fingerprint_row.addWidget(self.copy_fingerprint_button)
        coop_layout.addLayout(fingerprint_row)

        self.coop_warning_label = QLabel("")
        self.coop_warning_label.setObjectName("muted")
        self.coop_warning_label.setWordWrap(True)
        coop_layout.addWidget(self.coop_warning_label)

        ersc_title = QLabel("ERSC 只读设置")
        ersc_title.setObjectName("sectionHeader")
        coop_layout.addWidget(ersc_title)
        self.ersc_table = QTableWidget(0, 3)
        self.ersc_table.setObjectName("diagnosticsTable")
        self.ersc_table.setHorizontalHeaderLabels(["配置键", "当前值", "纳入指纹"])
        self._configure_table(self.ersc_table)
        ersc_header = self.ersc_table.horizontalHeader()
        ersc_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        ersc_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        ersc_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.ersc_table.setColumnWidth(0, 270)
        self.ersc_table.setColumnWidth(1, 180)
        self.ersc_table.setColumnWidth(2, 96)
        coop_layout.addWidget(self.ersc_table, 1)

        modules_title = QLabel("体验模块联机策略")
        modules_title.setObjectName("sectionHeader")
        coop_layout.addWidget(modules_title)
        self.coop_module_table = QTableWidget(0, 5)
        self.coop_module_table.setObjectName("diagnosticsTable")
        self.coop_module_table.setHorizontalHeaderLabels(
            ["模块", "状态", "联机策略", "版本", "一致性"]
        )
        self._configure_table(self.coop_module_table)
        module_header = self.coop_module_table.horizontalHeader()
        module_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        module_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        module_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        module_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        module_header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.coop_module_table.setColumnWidth(0, 220)
        self.coop_module_table.setColumnWidth(1, 76)
        self.coop_module_table.setColumnWidth(3, 90)
        self.coop_module_table.setColumnWidth(4, 96)
        coop_layout.addWidget(self.coop_module_table, 2)

        self.tabs.addTab(coop_tab, "联机与 ERSC")
        layout.addWidget(self.tabs, 1)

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
        coop: ExperienceCoopSnapshot | None = None,
        coop_error: str | None = None,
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
        self._set_coop_state(coop, coop_error)

    def _set_coop_state(
        self,
        coop: ExperienceCoopSnapshot | None,
        coop_error: str | None,
    ) -> None:
        self.fingerprint_field.clear()
        self.fingerprint_field.setToolTip("")
        self.copy_fingerprint_button.setEnabled(False)
        self.copy_fingerprint_button.setToolTip("复制网络兼容指纹")
        self.ersc_table.setRowCount(0)
        self.coop_module_table.setRowCount(0)

        if coop is None:
            self.metric_coop.set_value("不可用")
            self.coop_status_label.setText(
                coop_error or "联机与 ERSC 信息尚未加载"
            )
            self.coop_warning_label.setText("")
            self._append_ersc_row("-", "未读取", False, "")
            return

        self.metric_coop.set_value("已计算" if coop.ersc.ready else "需检查")
        status = "ERSC 就绪" if coop.ersc.ready else "ERSC 需要检查"
        if coop.ersc.dll_version:
            status += f" · {coop.ersc.dll_version}"
        self.coop_status_label.setText(status)
        self.fingerprint_field.setText(coop.network_fingerprint)
        self.fingerprint_field.setToolTip(coop.network_fingerprint)
        self.copy_fingerprint_button.setEnabled(bool(coop.network_fingerprint))

        warnings = list(coop.warnings)
        if coop_error:
            warnings.insert(0, coop_error)
        self.coop_warning_label.setText("；".join(warnings))
        self.coop_warning_label.setStyleSheet(
            f"color: {COLOR_WARN if warnings else COLOR_MUTED};"
        )

        for setting in (*coop.ersc.axes, *coop.ersc.world_rules):
            value = setting.display_value
            if setting.value is not None and setting.unit:
                value = f"{value}  ({setting.unit})"
            self._append_ersc_row(
                setting.key,
                value,
                setting.included_in_fingerprint,
                f"{setting.label} · {setting.key}",
            )

        if not coop.modules:
            self._append_module_row(
                "无体验模块",
                "停用",
                "-",
                "-",
                "-",
                "",
                COLOR_MUTED,
            )
            return
        for policy in coop.modules:
            if not policy.enabled:
                state = "停用"
                color = COLOR_MUTED
            elif policy.effective_enabled:
                state = "生效"
                color = COLOR_OK
            else:
                state = "未生效"
                color = COLOR_WARN
            self._append_module_row(
                policy.name,
                state,
                policy.strategy,
                policy.version,
                "必须一致" if policy.requires_matching else "本机独立",
                f"{policy.plugin_id} · {policy.note}",
                color,
            )

    def _copy_fingerprint(self) -> None:
        value = self.fingerprint_field.text().strip()
        if not value:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(value)
            self.copy_fingerprint_button.setToolTip("网络兼容指纹已复制")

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

    def _append_ersc_row(
        self,
        key: str,
        value: str,
        included: bool,
        tooltip: str,
    ) -> None:
        row = self.ersc_table.rowCount()
        self.ersc_table.insertRow(row)
        key_item = QTableWidgetItem(key)
        key_item.setToolTip(tooltip)
        value_item = QTableWidgetItem(value)
        value_item.setToolTip(tooltip)
        included_item = QTableWidgetItem("是" if included else "否")
        included_item.setForeground(QColor(COLOR_OK if included else COLOR_MUTED))
        included_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ersc_table.setItem(row, 0, key_item)
        self.ersc_table.setItem(row, 1, value_item)
        self.ersc_table.setItem(row, 2, included_item)

    def _append_module_row(
        self,
        name: str,
        state: str,
        strategy: str,
        version: str,
        matching: str,
        tooltip: str,
        state_color: str = COLOR_MUTED,
    ) -> None:
        row = self.coop_module_table.rowCount()
        self.coop_module_table.insertRow(row)
        name_item = QTableWidgetItem(name)
        name_item.setToolTip(tooltip)
        state_item = QTableWidgetItem(state)
        state_item.setForeground(QColor(state_color))
        state_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        strategy_item = QTableWidgetItem(strategy)
        strategy_item.setToolTip(f"{strategy}\n{tooltip}".strip())
        version_item = QTableWidgetItem(version)
        matching_item = QTableWidgetItem(matching)
        matching_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.coop_module_table.setItem(row, 0, name_item)
        self.coop_module_table.setItem(row, 1, state_item)
        self.coop_module_table.setItem(row, 2, strategy_item)
        self.coop_module_table.setItem(row, 3, version_item)
        self.coop_module_table.setItem(row, 4, matching_item)
