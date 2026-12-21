from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from er_mod_manager.adapters.me3 import Me3Profile
from er_mod_manager.ui.table_models import EntryFilterProxyModel, EntryTableModel
from er_mod_manager.ui.widgets import MetricItem


class ProfilePage(QWidget):
    profileChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._profiles: tuple[Me3Profile, ...] = ()
        self._current_profile: Me3Profile | None = None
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
        profile_label = QLabel("Profile")
        profile_label.setObjectName("sectionLabel")
        toolbar_layout.addWidget(profile_label)
        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(280)
        self.profile_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        toolbar_layout.addWidget(self.profile_combo, 1)
        self.entry_search = QLineEdit()
        self.entry_search.setPlaceholderText("搜索加载项或路径")
        self.entry_search.setClearButtonEnabled(True)
        self.entry_search.setMinimumWidth(220)
        toolbar_layout.addWidget(self.entry_search)
        layout.addWidget(toolbar)

        metrics = QHBoxLayout()
        metrics.setSpacing(8)
        self.stat_values: dict[str, MetricItem] = {}
        for key, label in (
            ("packages", "资源包"),
            ("natives", "原生 DLL"),
            ("missing_required", "缺失必需"),
            ("missing_optional", "缺失可选"),
        ):
            metric = MetricItem(label)
            metric.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Fixed,
            )
            metrics.addWidget(metric, 1)
            self.stat_values[key] = metric
        layout.addLayout(metrics)

        profile_header = QHBoxLayout()
        self.profile_title = QLabel("未选择 Profile")
        self.profile_title.setObjectName("sectionHeader")
        profile_header.addWidget(self.profile_title)
        profile_header.addStretch(1)
        self.profile_meta = QLabel("")
        self.profile_meta.setObjectName("muted")
        profile_header.addWidget(self.profile_meta)
        layout.addLayout(profile_header)

        self.profile_path = QLabel("")
        self.profile_path.setObjectName("muted")
        self.profile_path.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self.profile_path)

        self.entry_model = EntryTableModel(self)
        self.entry_proxy = EntryFilterProxyModel(self)
        self.entry_proxy.setSourceModel(self.entry_model)
        self.entry_proxy.setDynamicSortFilter(True)
        self.entry_table = QTableView()
        self.entry_table.setObjectName("entryTable")
        self.entry_table.setModel(self.entry_proxy)
        self.entry_table.setSortingEnabled(True)
        self.entry_table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.entry_table.verticalHeader().setVisible(False)
        self.entry_table.verticalHeader().setDefaultSectionSize(38)
        self.entry_table.horizontalHeader().setHighlightSections(False)
        self.entry_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.entry_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.entry_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.entry_table.setAlternatingRowColors(True)
        self.entry_table.setShowGrid(False)
        self.entry_table.setWordWrap(False)
        header = self.entry_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.entry_table.setColumnWidth(0, 84)
        self.entry_table.setColumnWidth(1, 230)
        self.entry_table.setColumnWidth(2, 124)
        self.entry_table.setColumnWidth(3, 72)
        self.entry_table.setColumnWidth(4, 92)
        layout.addWidget(self.entry_table, 1)

        self.profile_combo.currentIndexChanged.connect(self._on_profile_index_changed)
        self.entry_search.textChanged.connect(self._on_entry_search_changed)

    def set_profiles(
        self,
        profiles: tuple[Me3Profile, ...],
        *,
        selected_index: int | None = None,
    ) -> None:
        self._profiles = profiles
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        for profile in profiles:
            self.profile_combo.addItem(profile.display_name, str(profile.path))
            self.profile_combo.setItemData(
                self.profile_combo.count() - 1,
                str(profile.path),
                Qt.ItemDataRole.ToolTipRole,
            )
        if selected_index is not None and 0 <= selected_index < len(profiles):
            self.profile_combo.setCurrentIndex(selected_index)
        self.profile_combo.blockSignals(False)
        if selected_index is not None and 0 <= selected_index < len(profiles):
            self.show_profile(profiles[selected_index])
        else:
            self.clear()

    def show_profile(self, profile: Me3Profile) -> None:
        self._current_profile = profile
        self.profile_title.setText(profile.display_name)
        self.profile_path.setText(str(profile.path))
        self.profile_path.setToolTip(str(profile.path))
        self.entry_model.set_profile(profile)
        self._update_profile_meta()
        self.stat_values["packages"].set_value(len(profile.packages))
        self.stat_values["natives"].set_value(len(profile.natives))
        self.stat_values["missing_required"].set_value(len(profile.missing_required))
        self.stat_values["missing_optional"].set_value(len(profile.missing_optional))

    def _update_profile_meta(self) -> None:
        profile = self._current_profile
        if profile is None:
            self.profile_meta.setText("")
            return
        meta = [
            f"profileVersion {profile.profile_version}",
            f"savefile {profile.save_file or '默认'}",
        ]
        if self.entry_proxy.rowCount() != len(profile.entries):
            meta.append(f"显示 {self.entry_proxy.rowCount()} / {len(profile.entries)} 项")
        self.profile_meta.setText("   ·   ".join(meta))

    def clear(self) -> None:
        self._current_profile = None
        self.profile_title.setText("未发现 Profile")
        self.profile_path.setText("")
        self.profile_meta.setText("")
        for metric in self.stat_values.values():
            metric.set_value("0")
        self.entry_model.clear()

    def _on_profile_index_changed(self, index: int) -> None:
        if 0 <= index < len(self._profiles):
            self.show_profile(self._profiles[index])
        self.profileChanged.emit(index)

    def _on_entry_search_changed(self, text: str) -> None:
        self.entry_proxy.set_search_text(text)
        self._update_profile_meta()
