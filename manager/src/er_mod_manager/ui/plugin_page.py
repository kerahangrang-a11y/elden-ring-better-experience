from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from er_mod_manager.services.plugins import PluginDescriptor, PluginRegistry
from er_mod_manager.ui.icons import lucide_qicon
from er_mod_manager.ui.table_models import PluginFilterProxyModel, PluginTableModel
from er_mod_manager.ui.widgets import MetricItem, StatusBadge


class PluginPage(QWidget):
    selectionChanged = Signal(str)
    filesRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._environment_ready = False
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        toolbar = QFrame()
        toolbar.setObjectName("toolbar")
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(12, 8, 12, 8)
        toolbar_layout.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索已启用插件、ID、版本或配置路径")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setMinimumWidth(250)
        toolbar_layout.addWidget(self.search_input, 1)
        self.count_label = QLabel("0 / 0 已生效")
        self.count_label.setObjectName("muted")
        self.count_label.setMinimumWidth(112)
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        toolbar_layout.addWidget(self.count_label)
        layout.addWidget(toolbar)

        metrics = QHBoxLayout()
        metrics.setSpacing(8)
        self.metric_total = MetricItem("启用插件")
        self.metric_enabled = MetricItem("已生效")
        self.metric_effective = MetricItem("配置就绪")
        self.metric_errors = MetricItem("异常")
        for metric in (
            self.metric_total,
            self.metric_enabled,
            self.metric_effective,
            self.metric_errors,
        ):
            metric.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Fixed,
            )
            metrics.addWidget(metric, 1)
        layout.addLayout(metrics)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_table())
        splitter.addWidget(self._build_inspector())
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([790, 320])
        layout.addWidget(splitter, 1)

        self.search_input.textChanged.connect(self._on_filter_changed)

    def _build_table(self) -> QTableView:
        self.model = PluginTableModel(self)
        self.proxy = PluginFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.ItemDataRole.UserRole + 1)
        self.proxy.set_status_filter("enabled")

        self.table = QTableView()
        self.table.setObjectName("pluginTable")
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(1, Qt.SortOrder.AscendingOrder)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 54)
        self.table.setColumnWidth(2, 128)
        self.table.setColumnWidth(3, 92)
        self.table.setColumnWidth(4, 116)
        self.table.setColumnWidth(5, 132)
        self.table.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self.table.doubleClicked.connect(self._on_double_clicked)
        return self.table

    def _build_inspector(self) -> QFrame:
        inspector = QFrame()
        inspector.setObjectName("pluginInspector")
        inspector.setMinimumWidth(292)
        layout = QVBoxLayout(inspector)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(9)

        header = QHBoxLayout()
        title = QLabel("插件详情")
        title.setObjectName("sectionLabel")
        header.addWidget(title)
        header.addStretch(1)
        self.state_badge = StatusBadge("未选择", "muted")
        header.addWidget(self.state_badge)
        layout.addLayout(header)

        self.inspector_title = QLabel("选择一项插件")
        self.inspector_title.setObjectName("inspectorTitle")
        self.inspector_title.setWordWrap(True)
        layout.addWidget(self.inspector_title)

        self.inspector_meta = QLabel("")
        self.inspector_meta.setObjectName("inspectorMeta")
        self.inspector_meta.setWordWrap(True)
        layout.addWidget(self.inspector_meta)

        self.details_list = QListWidget()
        self.details_list.setObjectName("detailList")
        self.details_list.setWordWrap(True)
        self.details_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.details_list.setMaximumHeight(184)
        layout.addWidget(self.details_list)

        diagnostics_title = QLabel("诊断")
        diagnostics_title.setObjectName("sectionLabel")
        layout.addWidget(diagnostics_title)
        self.diagnostics_list = QListWidget()
        self.diagnostics_list.setObjectName("detailList")
        self.diagnostics_list.setWordWrap(True)
        self.diagnostics_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addWidget(self.diagnostics_list, 1)

        self.manage_files_button = QPushButton("配置与文件")
        self.manage_files_button.setObjectName("primaryButton")
        self.manage_files_button.setIcon(
            lucide_qicon(
                "sliders-horizontal",
                size=16,
                color="#071d1a",
                active_color="#071d1a",
                selected_color="#071d1a",
            )
        )
        self.manage_files_button.setIconSize(QSize(16, 16))
        self.manage_files_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.manage_files_button.setEnabled(False)
        self.manage_files_button.clicked.connect(self._request_files)
        layout.addWidget(self.manage_files_button)
        return inspector

    @property
    def filtered_count(self) -> int:
        return self.proxy.rowCount()

    def set_registry(
        self,
        registry: PluginRegistry,
        *,
        locked_pack_ids: frozenset[str] = frozenset(),
        preferred_pack_id: str | None = None,
    ) -> None:
        selected = preferred_pack_id or self.selected_pack_id()
        self.model.set_registry(registry, locked_pack_ids=locked_pack_ids)
        self._update_metrics()
        if selected:
            self.select_pack(selected)
        if self.selected_pack_id() is None and self.proxy.rowCount() > 0:
            self.table.selectRow(0)
        self._update_inspector()

    def clear(self) -> None:
        self.model.clear()
        self._update_metrics()
        self._update_inspector()

    def refresh_model_state(self) -> None:
        self._update_metrics()
        self._update_inspector()

    def set_environment_ready(self, ready: bool) -> None:
        self._environment_ready = ready
        self.manage_files_button.setEnabled(
            ready and self.selected_pack_id() is not None
        )

    def selected_pack_id(self) -> str | None:
        proxy_index = self.table.currentIndex()
        if not proxy_index.isValid():
            return None
        source_index = self.proxy.mapToSource(proxy_index)
        return self.model.pack_id(source_index.row())

    def select_pack(self, pack_id: str) -> bool:
        source_row = self.model.row_for_pack(pack_id)
        if source_row < 0:
            return False
        source_index = self.model.index(source_row, 1)
        proxy_index = self.proxy.mapFromSource(source_index)
        if not proxy_index.isValid():
            return False
        self.table.setCurrentIndex(proxy_index)
        self.table.selectRow(proxy_index.row())
        return True

    def _on_filter_changed(self, *_args) -> None:
        self.proxy.set_search_text(self.search_input.text())
        self._update_metrics()
        if self.selected_pack_id() is None and self.proxy.rowCount() > 0:
            self.table.selectRow(0)
        self._update_inspector()

    def _on_selection_changed(self, *_args) -> None:
        self._update_inspector()
        self.selectionChanged.emit(self.selected_pack_id() or "")

    def _on_double_clicked(self, proxy_index) -> None:
        if not proxy_index.isValid():
            return
        self.table.selectRow(proxy_index.row())
        pack_id = self.selected_pack_id()
        if pack_id:
            self.filesRequested.emit(pack_id)

    def _request_files(self) -> None:
        pack_id = self.selected_pack_id()
        if pack_id:
            self.filesRequested.emit(pack_id)

    def _update_metrics(self) -> None:
        enabled_rows = [
            row
            for row in range(self.model.rowCount())
            if self.model.is_enabled(row)
        ]
        descriptors = [
            descriptor
            for row in enabled_rows
            if (descriptor := self.model.descriptor(row)) is not None
        ]
        enabled_count = len(enabled_rows)
        effective = sum(
            1 for descriptor in descriptors if descriptor.effective_enabled
        )
        config_ready = sum(
            1
            for descriptor in descriptors
            if descriptor.config_files and descriptor.schema_ready
        )
        errors = sum(1 for descriptor in descriptors if descriptor.has_errors)
        self.metric_total.set_value(enabled_count)
        self.metric_enabled.set_value(effective)
        self.metric_effective.set_value(config_ready)
        self.metric_errors.set_value(errors)
        suffix = (
            f" · 显示 {self.filtered_count}"
            if self.filtered_count != enabled_count
            else ""
        )
        self.count_label.setText(
            f"{effective} / {enabled_count} 已生效{suffix}"
        )

    def _update_inspector(self) -> None:
        proxy_index = self.table.currentIndex()
        if not proxy_index.isValid():
            self._show_empty_inspector()
            return
        source_index = self.proxy.mapToSource(proxy_index)
        descriptor = self.model.descriptor(source_index.row())
        if descriptor is None:
            self._show_empty_inspector()
            return
        badge_text, badge_state = self._descriptor_badge(
            descriptor,
            pending=self.model.is_pending(source_index.row()),
        )
        self.state_badge.set_status(badge_text, badge_state)
        self.inspector_title.setText(descriptor.name)
        kind = self._plugin_kind(descriptor)
        self.inspector_meta.setText(
            f"{descriptor.version} · {kind} · {descriptor.pack_id}"
        )
        self.details_list.clear()
        rows = [
            f"来源：{descriptor.source_file or descriptor.pack_id}",
            f"激活：{descriptor.activation_id}",
            f"运行时：{descriptor.runtime_path or '无独立运行时'}",
            self._config_summary(descriptor),
        ]
        if descriptor.capabilities:
            rows.append(f"能力：{'、'.join(descriptor.capabilities)}")
        if descriptor.requires_core:
            rows.insert(2, f"依赖核心：{descriptor.requires_core}")
        for text in rows:
            self.details_list.addItem(text)
        self.diagnostics_list.clear()
        if descriptor.diagnostics:
            for diagnostic in descriptor.diagnostics:
                self.diagnostics_list.addItem(
                    f"{diagnostic.severity.upper()} · {diagnostic.code}\n"
                    f"{diagnostic.message}"
                )
        else:
            self.diagnostics_list.addItem("未发现诊断问题")
        self.manage_files_button.setEnabled(self._environment_ready)

    def _show_empty_inspector(self) -> None:
        self.state_badge.set_status("未选择", "muted")
        self.inspector_title.setText("选择一项插件")
        self.inspector_meta.setText("")
        self.details_list.clear()
        self.diagnostics_list.clear()
        self.manage_files_button.setEnabled(False)

    @staticmethod
    def _plugin_kind(descriptor: PluginDescriptor) -> str:
        if descriptor.status == "legacy":
            return "传统插件"
        if descriptor.status == "invalid":
            return "清单异常"
        return "v2 核心" if descriptor.activation_kind == "core" else "v2 模块"

    @staticmethod
    def _config_summary(descriptor: PluginDescriptor) -> str:
        if descriptor.status == "legacy":
            return "配置：传统格式"
        if not descriptor.config_files:
            return "配置：无"
        schema = "schema v2 就绪" if descriptor.schema_ready else "缺少 schema"
        return f"配置：{descriptor.config_count} 项 · {schema}"

    @staticmethod
    def _descriptor_badge(
        descriptor: PluginDescriptor,
        *,
        pending: bool = False,
    ) -> tuple[str, str]:
        if descriptor.has_errors:
            return "异常", "danger"
        if pending:
            return "处理中", "warn"
        if not descriptor.enabled:
            return "已停用", "muted"
        if descriptor.effective_enabled:
            return "已生效", "ok"
        return "未生效", "warn"
