from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from er_mod_manager import __version__
from er_mod_manager.adapters.me3 import Me3Profile
from er_mod_manager.paths import DEFAULT_CONFIG_PATH
from er_mod_manager.services.environment import EnvironmentSnapshot
from er_mod_manager.services.installer import (
    LOCKED_PACK_IDS,
    PackDeletionResult,
    PackInstallError,
    running_game_processes,
)
from er_mod_manager.services.launch_entries import (
    LaunchEntryError,
    LaunchEntryRunResult,
    LaunchEntrySnapshot,
    register_manual_launch_entry,
    remove_manual_launch_entry,
    run_launch_entry,
)
from er_mod_manager.services.managed_storage import (
    StorageDeleteResult,
    StorageError,
    StorageInventory,
    format_storage_size,
)
from er_mod_manager.ui.activity_page import ActivityPage
from er_mod_manager.ui.diagnostics_page import DiagnosticsPage
from er_mod_manager.ui.disabled_plugins_page import DisabledPluginsPage
from er_mod_manager.ui.icons import lucide_qicon
from er_mod_manager.ui.launch_entries_page import LaunchEntriesPage
from er_mod_manager.ui.pack_files_dialog import PackFilesDialog
from er_mod_manager.ui.plugin_page import PluginPage
from er_mod_manager.ui.profile_page import ProfilePage
from er_mod_manager.ui.snapshot import (
    WindowSnapshot,
    delete_pack_and_snapshot,
    delete_storage_and_snapshot,
    load_window_snapshot,
    toggle_pack_and_snapshot,
)
from er_mod_manager.ui.storage_page import StoragePage
from er_mod_manager.ui.table_models import COLOR_DANGER, COLOR_MUTED, COLOR_OK, COLOR_WARN
from er_mod_manager.ui.tasks import TaskRunner


class MainWindow(QMainWindow):
    def __init__(
        self,
        config_path: Path | None = None,
        *,
        defer_initial_refresh: bool = False,
        async_operations: bool = False,
    ) -> None:
        super().__init__()
        self.config_path = Path(config_path or DEFAULT_CONFIG_PATH).resolve()
        self.async_operations = async_operations
        self.profiles: tuple[Me3Profile, ...] = ()
        self.environment: EnvironmentSnapshot | None = None
        self.pack_ledger: dict | None = None
        self.preferred_pack_id: str | None = None
        self.plugin_registry = None
        self.coop_snapshot = None
        self.coop_error: str | None = None
        self.launch_entries: LaunchEntrySnapshot | None = None
        self.storage_inventory: StorageInventory | None = None
        self._preferred_profile_path: Path | None = None
        self._task_context: dict[str, tuple[str, dict]] = {}
        self._refresh_generation = 0
        self._state_epoch = 0
        self._closing = False

        self.task_runner = TaskRunner(self)
        self.task_runner.completed.connect(self._on_task_completed)
        self.task_runner.failed.connect(self._on_task_failed)
        self.task_runner.busy_changed.connect(self._on_busy_changed)

        self.setWindowTitle("ER Mod Manager")
        self.resize(1320, 820)
        self.setMinimumSize(1040, 660)
        self._build_ui()
        if not defer_initial_refresh:
            self.refresh()

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)

        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_nav())
        root_layout.addWidget(self._build_content(), 1)

    def _build_nav(self) -> QFrame:
        nav = QFrame()
        nav.setObjectName("navRail")
        nav.setFixedWidth(236)
        layout = QVBoxLayout(nav)
        layout.setContentsMargins(14, 18, 14, 14)
        layout.setSpacing(8)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        brand = QLabel("ER Mod Manager")
        brand.setObjectName("brand")
        brand_row.addWidget(brand)
        brand_row.addStretch(1)
        layout.addLayout(brand_row)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        subtitle = QLabel("OFFLINE / ME3")
        subtitle.setObjectName("brandSub")
        meta_row.addWidget(subtitle)
        meta_row.addStretch(1)
        version = QLabel(f"v{__version__}")
        version.setObjectName("versionTag")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        meta_row.addWidget(version)
        layout.addLayout(meta_row)
        layout.addSpacing(12)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        nav_items = (
            ("插件", "插件工作台", "blocks"),
            ("停用插件", "停用插件", "archive"),
            ("备份与归档", "备份与归档", "database-backup"),
            ("Profile", "Profile 加载链", "layers"),
            ("启动入口", "启动入口", "rocket"),
            ("诊断", "环境诊断", "activity"),
            ("操作记录", "操作记录", "rotate-ccw-clock"),
        )
        self.nav_buttons: list[QPushButton] = []
        for index, (label, _title, icon_name) in enumerate(nav_items):
            button = QPushButton(label)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setIcon(lucide_qicon(icon_name, size=18))
            button.setIconSize(QSize(18, 18))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(
                lambda checked, page_index=index: (
                    self._show_page(page_index) if checked else None
                )
            )
            self.nav_group.addButton(button, index)
            self.nav_buttons.append(button)
            layout.addWidget(button)

        self.nav_buttons[0].setChecked(True)
        layout.addSpacing(14)
        section = QLabel("运行环境")
        section.setObjectName("sectionLabel")
        layout.addWidget(section)
        self.env_rows: dict[str, tuple[QLabel, QLabel]] = {}
        for key, label in (
            ("game", "游戏"),
            ("me3", "me3"),
            ("profiles", "Profile"),
            ("save", "存档目录"),
        ):
            row = QFrame()
            row.setObjectName("envRow")
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(9, 6, 9, 6)
            row_layout.setSpacing(8)
            dot = QLabel()
            dot.setFixedSize(8, 8)
            text = QLabel(label)
            text.setObjectName("envText")
            row_layout.addWidget(dot)
            row_layout.addWidget(text, 1)
            layout.addWidget(row)
            self.env_rows[key] = (dot, text)

        layout.addStretch(1)
        self.sidebar_footer = QLabel("")
        self.sidebar_footer.setObjectName("sidebarFooter")
        self.sidebar_footer.setWordWrap(True)
        self.sidebar_footer.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self.sidebar_footer)
        return nav

    def _build_content(self) -> QFrame:
        content = QFrame()
        content.setObjectName("contentFrame")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        top_bar = QFrame()
        top_bar.setObjectName("topBar")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(24, 14, 24, 14)
        top_layout.setSpacing(14)
        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        self.page_title = QLabel("插件工作台")
        self.page_title.setObjectName("pageTitle")
        self.page_subtitle = QLabel("等待环境")
        self.page_subtitle.setObjectName("pageSubtitle")
        self.page_subtitle.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        title_column.addWidget(self.page_title)
        title_column.addWidget(self.page_subtitle)
        top_layout.addLayout(title_column, 1)

        self.job_status = QLabel("就绪")
        self.job_status.setObjectName("jobStatus")
        top_layout.addWidget(self.job_status)
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.setObjectName("secondaryButton")
        self.refresh_button.setIcon(lucide_qicon("refresh-cw", size=16))
        self.refresh_button.setIconSize(QSize(16, 16))
        self.refresh_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_button.clicked.connect(self._on_refresh_requested)
        top_layout.addWidget(self.refresh_button)
        layout.addWidget(top_bar)

        self.banner_host = QWidget()
        banner_layout = QVBoxLayout(self.banner_host)
        banner_layout.setContentsMargins(24, 10, 24, 0)
        self.banner = QLabel("")
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        self.banner.hide()
        banner_layout.addWidget(self.banner)
        self.banner_host.hide()
        layout.addWidget(self.banner_host)

        page_host = QFrame()
        page_layout = QVBoxLayout(page_host)
        page_layout.setContentsMargins(24, 16, 24, 22)
        page_layout.setSpacing(0)
        self.stack = QStackedWidget()
        self.plugin_page = PluginPage()
        self.disabled_plugins_page = DisabledPluginsPage()
        self.storage_page = StoragePage()
        self.profile_page = ProfilePage()
        self.launch_entries_page = LaunchEntriesPage()
        self.diagnostics_page = DiagnosticsPage()
        self.activity_page = ActivityPage()
        for page in (
            self.plugin_page,
            self.disabled_plugins_page,
            self.storage_page,
            self.profile_page,
            self.launch_entries_page,
            self.diagnostics_page,
            self.activity_page,
        ):
            self.stack.addWidget(page)
        page_layout.addWidget(self.stack)
        layout.addWidget(page_host, 1)

        self.plugin_model = self.plugin_page.model
        self.plugin_table = self.plugin_page.table
        self.manage_files_button = self.plugin_page.manage_files_button
        self.plugin_count = self.plugin_page.count_label
        self.plugin_model.pack_enabled_requested.connect(
            self._set_pack_enabled,
            Qt.ConnectionType.QueuedConnection,
        )
        self.entry_model = self.profile_page.entry_model
        self.entry_table = self.profile_page.entry_table
        self.page_path = self.page_subtitle
        self.plugin_page.filesRequested.connect(self._open_pack_files)
        self.plugin_page.selectionChanged.connect(self._on_plugin_selection_changed)
        self.disabled_plugins_page.enableRequested.connect(
            lambda pack_id: self._set_pack_enabled(pack_id, True)
        )
        self.disabled_plugins_page.deleteRequested.connect(self._delete_plugin)
        self.storage_page.deleteRequested.connect(self._delete_storage_item)
        self.profile_page.profileChanged.connect(self._on_profile_selection_changed)
        self.launch_entries_page.manualEntryRequested.connect(
            self._register_launch_entry
        )
        self.launch_entries_page.manualEntryRemovalRequested.connect(
            self._remove_launch_entry
        )
        self.launch_entries_page.runEntryRequested.connect(
            self._run_launch_entry
        )
        self._show_page(0)
        return content

    def _show_page(self, index: int) -> None:
        if not (0 <= index < self.stack.count()):
            return
        self.stack.setCurrentIndex(index)
        self.page_title.setText(
            (
                "插件工作台",
                "停用插件",
                "备份与归档",
                "Profile 加载链",
                "启动入口",
                "环境诊断",
                "操作记录",
            )[index]
        )
        self._update_page_subtitle()

    def _update_page_subtitle(self) -> None:
        index = self.stack.currentIndex()
        if index == 0:
            total = self.plugin_model.enabled_count
            effective = self.plugin_model.effective_count
            self.page_subtitle.setText(
                f"{effective} / {total} 已生效 · {len(self.profiles)} 个 Profile"
                if self.environment is not None
                else "等待环境"
            )
        elif index == 1:
            disabled_count = (
                sum(
                    1
                    for plugin in self.plugin_registry.plugins
                    if not plugin.enabled
                )
                if self.plugin_registry is not None
                else 0
            )
            self.page_subtitle.setText(
                f"{disabled_count} 个已停用插件"
                if self.environment is not None
                else "等待环境"
            )
        elif index == 2:
            if self.environment is None or self.storage_inventory is None:
                self.page_subtitle.setText("等待环境")
            else:
                self.page_subtitle.setText(
                    f"{self.storage_inventory.reclaimable_count} 项可清理 · "
                    f"{format_storage_size(self.storage_inventory.reclaimable_size_bytes)}"
                )
        elif index == 3:
            if self._preferred_profile_path is not None:
                self.page_subtitle.setText(str(self._preferred_profile_path))
            else:
                self.page_subtitle.setText("未选择 Profile")
        elif index == 4:
            if self.launch_entries is None:
                self.page_subtitle.setText("等待环境")
            else:
                self.page_subtitle.setText(
                    f"{self.launch_entries.linked_count} / {self.launch_entries.total_count}"
                    f" 已接入 · {self.launch_entries.unrecognized_count} 个待人工确认"
                )
        elif index == 5:
            environment_count = (
                len(self.environment.path_statuses) if self.environment is not None else 0
            )
            diagnostic_count = (
                sum(len(item.diagnostics) for item in self.plugin_registry.plugins)
                if self.plugin_registry is not None
                else 0
            )
            self.page_subtitle.setText(
                f"{environment_count} 条路径检查 · {diagnostic_count} 条插件诊断"
            )
        else:
            self.page_subtitle.setText(f"本次会话 {len(self.activity_page.entries)} 条记录")

    @staticmethod
    def _section_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sectionLabel")
        return label

    def _set_env_row(self, key: str, text: str, state: str) -> None:
        dot, label = self.env_rows[key]
        label.setText(text)
        colors = {
            "ok": COLOR_OK,
            "warn": COLOR_WARN,
            "bad": COLOR_DANGER,
            "idle": COLOR_MUTED,
        }
        dot.setStyleSheet(
            f"background-color: {colors.get(state, COLOR_MUTED)}; border-radius: 4px;"
        )

    def _show_banner(self, text: str, severity: str) -> None:
        normalized = severity if severity in {"success", "danger", "warning", "info"} else "info"
        self.banner.setProperty("severity", normalized)
        self.banner.setStyleSheet("")
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        self.banner.setText(text)
        self.banner_host.show()
        self.banner.show()
        self.banner.update()

    def _hide_banner(self) -> None:
        self.banner.hide()
        self.banner_host.hide()

    def _on_plugin_selection_changed(self, pack_id: str) -> None:
        if pack_id:
            self.preferred_pack_id = pack_id
        self._update_page_subtitle()

    def _on_profile_selection_changed(self, index: int) -> None:
        if not (0 <= index < len(self.profiles)):
            return
        profile = self.profiles[index]
        self._preferred_profile_path = profile.path
        self._apply_profile_notice(profile)
        self._update_page_subtitle()

    def _on_refresh_requested(self) -> None:
        if self.async_operations:
            self.start_async_refresh(record_activity=True)
        else:
            self.refresh()
            self._record_activity("刷新状态", "已重新读取环境、账本和 Profile", "success")

    def start_async_refresh(self, *, record_activity: bool = False) -> None:
        if not self.async_operations:
            self.refresh()
            if record_activity:
                self._record_activity("刷新状态", "已重新读取环境、账本和 Profile", "success")
            return
        if self._closing:
            return
        self._refresh_generation += 1
        generation = self._refresh_generation
        epoch = self._state_epoch
        try:
            task_id = self.task_runner.submit_read(
                "刷新管理器",
                lambda: load_window_snapshot(self.config_path),
            )
        except RuntimeError as exc:
            self._show_banner(f"无法启动刷新任务：{exc}", "danger")
            return
        self._task_context[task_id] = (
            "refresh",
            {
                "generation": generation,
                "epoch": epoch,
                "record_activity": record_activity,
            },
        )

    def refresh(self) -> None:
        selected_pack_id = self._selected_pack_id()
        if selected_pack_id:
            self.preferred_pack_id = selected_pack_id
        self._apply_snapshot(load_window_snapshot(self.config_path))

    def _apply_snapshot(self, snapshot: WindowSnapshot) -> None:
        if snapshot.fatal_error is not None:
            self._show_environment_failure(snapshot.fatal_error)
            return
        if snapshot.environment is None:
            self._show_environment_failure("环境快照缺失")
            return

        environment = snapshot.environment
        self.environment = environment
        self.pack_ledger = snapshot.pack_ledger
        self.plugin_registry = snapshot.plugin_registry
        self.coop_snapshot = snapshot.coop_snapshot
        self.coop_error = snapshot.coop_error
        self.launch_entries = snapshot.launch_entries
        self.storage_inventory = snapshot.storage_inventory
        self.profiles = snapshot.profiles

        game_ok = environment.status("game_exe").exists and environment.status("game_dir").exists
        me3_ok = environment.status("me3_exe").exists
        profiles_status = environment.status("me3_profiles_dir")
        generated_status = environment.status("generated_profiles_dir")
        save_ok = environment.status("save_source_dir").exists
        self._set_env_row(
            "game",
            "游戏  已识别" if game_ok else "游戏  路径缺失",
            "ok" if game_ok else "bad",
        )
        self._set_env_row(
            "me3",
            "me3  已识别" if me3_ok else "me3  缺失",
            "ok" if me3_ok else "bad",
        )
        self._set_env_row(
            "profiles",
            f"Profile  {len(snapshot.profiles)} 个",
            "ok" if snapshot.profiles else "warn",
        )
        self._set_env_row(
            "save",
            "存档目录  已发现" if save_ok else "存档目录  缺失",
            "ok" if save_ok else "bad",
        )
        game_dir_text = str(environment.path("game_dir"))
        self.sidebar_footer.setText(game_dir_text)
        self.sidebar_footer.setToolTip(game_dir_text)
        self.plugin_page.set_environment_ready(True)
        self.disabled_plugins_page.set_environment_ready(True)
        self.storage_page.set_environment_ready(True)

        preferred_pack = self.preferred_pack_id or self._selected_pack_id()
        if snapshot.plugin_registry is not None:
            self.plugin_page.set_registry(
                snapshot.plugin_registry,
                locked_pack_ids=frozenset(LOCKED_PACK_IDS),
                preferred_pack_id=preferred_pack,
            )
        else:
            self.plugin_page.clear()
        if snapshot.plugin_registry is not None:
            self.disabled_plugins_page.set_registry(snapshot.plugin_registry)
        else:
            self.disabled_plugins_page.clear()
        if snapshot.storage_inventory is not None:
            self.storage_page.set_inventory(snapshot.storage_inventory)
        else:
            self.storage_page.clear()
        selected_pack = self.plugin_page.selected_pack_id()
        if selected_pack:
            self.preferred_pack_id = selected_pack

        self.diagnostics_page.set_state(
            environment,
            snapshot.plugin_registry,
            snapshot.coop_snapshot,
            snapshot.coop_error,
        )
        self.launch_entries_page.set_launch_entries(snapshot.launch_entries)
        target_index = self._choose_profile_index(snapshot.profiles, snapshot.pack_ledger)
        if snapshot.profiles:
            self.profile_page.set_profiles(
                snapshot.profiles,
                selected_index=target_index,
            )
            self._preferred_profile_path = snapshot.profiles[target_index].path
        else:
            self.profile_page.set_profiles((), selected_index=None)
            self._preferred_profile_path = None

        if snapshot.ledger_error is not None:
            self._show_banner(snapshot.ledger_error, "danger")
        elif snapshot.plugin_error is not None:
            self._show_banner(f"读取插件清单失败：{snapshot.plugin_error}", "danger")
        elif snapshot.launch_error is not None:
            self._show_banner(f"读取启动入口登记失败：{snapshot.launch_error}", "danger")
        elif snapshot.storage_error is not None:
            self._show_banner(f"读取备份与归档失败：{snapshot.storage_error}", "danger")
        elif (
            snapshot.storage_inventory is not None
            and snapshot.storage_inventory.scan_errors
        ):
            first_error = snapshot.storage_inventory.scan_errors[0]
            remaining = len(snapshot.storage_inventory.scan_errors) - 1
            suffix = f"（另有 {remaining} 条）" if remaining else ""
            self._show_banner(
                f"部分归档或备份目录无法读取：{first_error}{suffix}",
                "warning",
            )
        elif not snapshot.profiles:
            if profiles_status.exists or generated_status.exists:
                self._show_banner("未在配置目录或生成目录找到 .me3 文件", "warning")
            else:
                self._show_banner(
                    f"me3 profile 目录不存在：{profiles_status.path}",
                    "danger",
                )
        else:
            self._apply_profile_notice(snapshot.profiles[target_index])
        self._update_page_subtitle()

    def _choose_profile_index(
        self,
        profiles: tuple[Me3Profile, ...],
        ledger: dict | None,
    ) -> int:
        if not profiles:
            return 0
        if self._preferred_profile_path is not None:
            for index, profile in enumerate(profiles):
                if profile.path == self._preferred_profile_path:
                    return index
        preferred_names: list[str] = []
        if ledger is not None:
            generated_name = ledger.get("generated_profile", {}).get("file_name")
            if isinstance(generated_name, str) and generated_name:
                preferred_names.append(generated_name)
        preferred_names.extend(
            (
                "convergence - singleplayer-managed.me3",
                "convergence-managed.me3",
                "convergence.me3",
            )
        )
        for preferred_name in dict.fromkeys(preferred_names):
            for index, profile in enumerate(profiles):
                if profile.path.name.casefold() == preferred_name.casefold():
                    return index
        return next(
            (index for index, profile in enumerate(profiles) if profile.valid),
            0,
        )

    def _apply_profile_notice(self, profile: Me3Profile) -> None:
        if profile.parse_error:
            self._show_banner(profile.parse_error, "danger")
        elif profile.missing_required:
            names = "、".join(entry.identifier for entry in profile.missing_required)
            self._show_banner(f"缺少必需文件：{names}", "danger")
        elif profile.warnings:
            self._show_banner("；".join(profile.warnings), "warning")
        elif profile.missing_optional:
            names = "、".join(entry.identifier for entry in profile.missing_optional)
            self._show_banner(f"可选项缺失：{names}", "warning")
        else:
            self._hide_banner()

    def _show_environment_failure(self, detail: str) -> None:
        self.environment = None
        self.pack_ledger = None
        self.plugin_registry = None
        self.coop_snapshot = None
        self.coop_error = None
        self.launch_entries = None
        self.storage_inventory = None
        self.profiles = ()
        self._preferred_profile_path = None
        self.plugin_page.set_environment_ready(False)
        self.plugin_page.clear()
        self.disabled_plugins_page.set_environment_ready(False)
        self.disabled_plugins_page.clear()
        self.storage_page.set_environment_ready(False)
        self.storage_page.clear()
        self.profile_page.set_profiles((), selected_index=None)
        self.diagnostics_page.set_state(None, None, None, None)
        self.launch_entries_page.set_launch_entries(None)
        for key, label in (
            ("game", "游戏  未检查"),
            ("me3", "me3  未检查"),
            ("profiles", "Profile  未检查"),
            ("save", "存档目录  未检查"),
        ):
            self._set_env_row(key, label, "bad")
        self.sidebar_footer.setText("")
        self._show_banner(f"无法读取管理器配置：{detail}", "danger")
        self._update_page_subtitle()

    def _selected_pack_id(self) -> str | None:
        return self.plugin_page.selected_pack_id()

    def _set_pack_enabled(self, pack_id: str, enabled: bool) -> None:
        if self.environment is None:
            self.plugin_model.reject_pack_enabled_request(pack_id, enabled)
            self.plugin_model.finish_pack_request(pack_id)
            self._show_banner(f"拒绝切换插件：{pack_id}，环境尚未就绪", "danger")
            return
        if self.async_operations:
            self._queue_pack_toggle(pack_id, enabled)
            return
        try:
            snapshot = toggle_pack_and_snapshot(
                self.config_path,
                self.environment,
                pack_id,
                enabled,
                running_game_processes,
            )
        except PackInstallError as exc:
            self.plugin_model.reject_pack_enabled_request(pack_id, enabled)
            self.refresh()
            self._show_banner(f"切换插件失败：{exc}", "danger")
            self._record_activity("切换插件", f"{pack_id}：{exc}", "danger")
            return
        self._apply_snapshot(snapshot)
        state = "已启用" if enabled else "已停用"
        self._show_banner(
            f"{pack_id} {state}，加载链与激活快照已同步。",
            "success",
        )
        self._record_activity("切换插件", f"{pack_id} {state}", "success")

    def _queue_pack_toggle(self, pack_id: str, enabled: bool) -> None:
        if not self.plugin_model.begin_pack_request(pack_id, enabled):
            return
        environment = self.environment
        if environment is None:
            self.plugin_model.reject_pack_enabled_request(pack_id, enabled)
            self.plugin_model.finish_pack_request(pack_id)
            return
        self._state_epoch += 1
        try:
            task_id = self.task_runner.submit_write(
                f"切换插件 {pack_id}",
                lambda: toggle_pack_and_snapshot(
                    self.config_path,
                    environment,
                    pack_id,
                    enabled,
                    running_game_processes,
                ),
            )
        except RuntimeError as exc:
            self.plugin_model.reject_pack_enabled_request(pack_id, enabled)
            self.plugin_model.finish_pack_request(pack_id)
            self._show_banner(f"切换插件失败：{exc}", "danger")
            return
        self._task_context[task_id] = (
            "toggle",
            {"pack_id": pack_id, "enabled": enabled},
        )

    def _delete_plugin(self, pack_id: str) -> None:
        descriptor = self.disabled_plugins_page.descriptor(pack_id)
        if descriptor is None:
            self._show_banner("只能删除当前停用列表中的插件", "danger")
            return
        if self.environment is None:
            self._show_banner(f"拒绝删除插件：{pack_id}，环境尚未就绪", "danger")
            return

        environment = self.environment
        if self.async_operations:
            self._state_epoch += 1
            try:
                task_id = self.task_runner.submit_write(
                    f"删除插件 {pack_id}",
                    lambda: delete_pack_and_snapshot(
                        self.config_path,
                        environment,
                        pack_id,
                        running_game_processes,
                    ),
                )
            except RuntimeError as exc:
                self._show_banner(f"删除插件失败：{exc}", "danger")
                return
            self._task_context[task_id] = (
                "delete",
                {"pack_id": pack_id, "name": descriptor.name},
            )
            return

        try:
            snapshot, deletion = delete_pack_and_snapshot(
                self.config_path,
                environment,
                pack_id,
                running_game_processes,
            )
        except PackInstallError as exc:
            self._show_banner(f"删除插件失败：{exc}", "danger")
            self._record_activity("删除插件", f"{descriptor.name}：{exc}", "danger")
            return
        self._apply_deletion_result(snapshot, deletion)

    def _apply_deletion_result(
        self,
        snapshot: WindowSnapshot,
        deletion: PackDeletionResult,
    ) -> None:
        if self.preferred_pack_id == deletion.pack_id:
            self.preferred_pack_id = None
        self._apply_snapshot(snapshot)
        if deletion.warnings:
            self._show_banner(
                f"已删除 {deletion.name}，但有 {len(deletion.warnings)} 个暂存清理警告。",
                "warning",
            )
        else:
            self._show_banner(
                f"已永久删除 {deletion.name}，停用区文件、加载链与账本已同步清理；"
                "归档和备份已保留。",
                "success",
            )
        self._record_activity(
            "删除插件",
            f"{deletion.name}（{deletion.pack_id}）已永久删除",
            "warning" if deletion.warnings else "success",
        )

    def _register_launch_entry(self, raw_path: str) -> None:
        self._change_manual_launch_entry("register", raw_path)

    def _remove_launch_entry(self, raw_path: str) -> None:
        self._change_manual_launch_entry("remove", raw_path)

    def _delete_storage_item(self, item_id: str) -> None:
        item = self.storage_page.item(item_id)
        if item is None:
            self._show_banner("只能清理当前列表中的归档或备份", "danger")
            return
        if self.environment is None:
            self._show_banner(
                f"拒绝清理归档或备份：{item.name}，环境尚未就绪",
                "danger",
            )
            return

        environment = self.environment
        if self.async_operations:
            self._state_epoch += 1
            try:
                task_id = self.task_runner.submit_write(
                    f"清理{item.kind_label} {item.name}",
                    lambda: delete_storage_and_snapshot(
                        self.config_path,
                        environment,
                        item_id,
                        running_game_processes,
                    ),
                )
            except RuntimeError as exc:
                self._show_banner(f"清理归档或备份失败：{exc}", "danger")
                return
            self._task_context[task_id] = (
                "storage_delete",
                {
                    "item_id": item_id,
                    "name": item.name,
                    "kind_label": item.kind_label,
                },
            )
            return

        try:
            snapshot, deletion = delete_storage_and_snapshot(
                self.config_path,
                environment,
                item_id,
                running_game_processes,
            )
        except (StorageError, OSError) as exc:
            self._show_banner(f"清理归档或备份失败：{exc}", "danger")
            self._record_activity(
                "清理归档与备份",
                f"{item.kind_label}：{item.name}：{exc}",
                "danger",
            )
            return
        self._apply_storage_deletion_result(snapshot, deletion)

    def _apply_storage_deletion_result(
        self,
        snapshot: WindowSnapshot,
        deletion: StorageDeleteResult,
    ) -> None:
        self._apply_snapshot(snapshot)
        manifest_note = (
            f"已同步更新 {len(deletion.manifest_paths)} 份路径清单。"
            if deletion.manifest_paths
            else ""
        )
        if deletion.warnings:
            self._show_banner(
                f"已删除{deletion.kind_label} {deletion.name}，"
                f"但有 {len(deletion.warnings)} 个暂存清理警告。{manifest_note}",
                "warning",
            )
        else:
            self._show_banner(
                f"已删除{deletion.kind_label} {deletion.name}。{manifest_note}",
                "success",
            )
        self._record_activity(
            "清理归档与备份",
            f"{deletion.kind_label}：{deletion.name} 已永久删除",
            "warning" if deletion.warnings else "success",
        )

    def _change_manual_launch_entry(self, action: str, raw_path: str) -> None:
        if self.environment is None:
            self._show_banner("环境尚未就绪，无法更新启动入口", "danger")
            return
        entry_name = Path(raw_path).name or raw_path
        action_label = "人工接入" if action == "register" else "移除人工接入"
        if self.async_operations:
            self._state_epoch += 1
            environment = self.environment
            callback = (
                (lambda: register_manual_launch_entry(environment, raw_path))
                if action == "register"
                else (lambda: remove_manual_launch_entry(environment, raw_path))
            )
            try:
                task_id = self.task_runner.submit_write(
                    f"{action_label} {entry_name}",
                    callback,
                )
            except RuntimeError as exc:
                self._show_banner(f"{action_label}失败：{exc}", "danger")
                return
            self._task_context[task_id] = (
                "launch_entry",
                {"action": action, "path": raw_path},
            )
            return

        try:
            launch_snapshot = (
                register_manual_launch_entry(self.environment, raw_path)
                if action == "register"
                else remove_manual_launch_entry(self.environment, raw_path)
            )
        except LaunchEntryError as exc:
            self._show_banner(f"{action_label}失败：{exc}", "danger")
            self._record_activity(action_label, f"{entry_name}：{exc}", "danger")
            return
        self._apply_launch_entry_snapshot(launch_snapshot, action, raw_path)

    def _apply_launch_entry_snapshot(
        self,
        snapshot: LaunchEntrySnapshot,
        action: str,
        raw_path: str,
    ) -> None:
        self.launch_entries = snapshot
        self.launch_entries_page.set_launch_entries(snapshot)
        entry_name = Path(raw_path).name or raw_path
        if snapshot.error is not None:
            self._show_banner(
                f"启动入口已更新，但人工登记文件存在问题：{snapshot.error}",
                "warning",
            )
        elif action == "register":
            self._show_banner(f"已人工接入启动入口：{entry_name}", "success")
        else:
            self._show_banner(f"已移除人工登记：{entry_name}", "success")
        action_text = "接入启动入口" if action == "register" else "移除启动入口人工登记"
        self._record_activity(action_text, entry_name, "success")
        self._update_page_subtitle()

    def _run_launch_entry(self, raw_path: str) -> None:
        if self.environment is None:
            self._show_banner("环境尚未就绪，无法运行启动入口", "danger")
            return
        entry_name = Path(raw_path).name or raw_path
        environment = self.environment
        if self.async_operations:
            try:
                task_id = self.task_runner.submit_write(
                    f"运行启动入口 {entry_name}",
                    lambda: run_launch_entry(
                        environment,
                        raw_path,
                        process_checker=running_game_processes,
                    ),
                )
            except RuntimeError as exc:
                self._show_banner(f"运行启动入口失败：{exc}", "danger")
                return
            self._task_context[task_id] = ("launch_run", {"path": raw_path})
            return

        try:
            result = run_launch_entry(
                environment,
                raw_path,
                process_checker=running_game_processes,
            )
        except LaunchEntryError as exc:
            self._show_banner(f"运行启动入口失败：{exc}", "danger")
            self._record_activity("运行启动入口", f"{entry_name}：{exc}", "danger")
            return
        self._handle_launch_run_result(result)

    def _handle_launch_run_result(self, result: LaunchEntryRunResult) -> None:
        self._show_banner(
            f"已启动入口：{result.label}（PID {result.pid}），日志：{result.log_path}",
            "success",
        )
        self._record_activity(
            "运行启动入口",
            f"{result.path.name} 已启动（PID {result.pid}，来源：{result.source_label}）",
            "success",
        )

    def _on_task_completed(self, task_id: str, result: object) -> None:
        context = self._task_context.pop(task_id, None)
        if context is None:
            return
        kind, payload = context
        if kind == "refresh":
            if (
                payload["generation"] != self._refresh_generation
                or payload["epoch"] != self._state_epoch
            ):
                return
            if not isinstance(result, WindowSnapshot):
                self._show_banner("刷新任务返回了无效结果", "danger")
                return
            self._apply_snapshot(result)
            if payload["record_activity"]:
                self._record_activity(
                    "刷新状态",
                    "已重新读取环境、账本和 Profile",
                    "success",
                )
            return
        if kind == "toggle" and isinstance(result, WindowSnapshot):
            pack_id = str(payload["pack_id"])
            enabled = bool(payload["enabled"])
            self._apply_snapshot(result)
            self.plugin_model.finish_pack_request(pack_id)
            self.plugin_page.refresh_model_state()
            state = "已启用" if enabled else "已停用"
            self._show_banner(
                f"{pack_id} {state}，加载链与激活快照已同步。",
                "success",
            )
            self._record_activity("切换插件", f"{pack_id} {state}", "success")
            return
        if (
            kind == "delete"
            and isinstance(result, tuple)
            and len(result) == 2
            and isinstance(result[0], WindowSnapshot)
            and isinstance(result[1], PackDeletionResult)
        ):
            self._apply_deletion_result(result[0], result[1])
            return
        if (
            kind == "storage_delete"
            and isinstance(result, tuple)
            and len(result) == 2
            and isinstance(result[0], WindowSnapshot)
            and isinstance(result[1], StorageDeleteResult)
        ):
            self._apply_storage_deletion_result(result[0], result[1])
            return
        if kind == "launch_entry" and isinstance(result, LaunchEntrySnapshot):
            self._apply_launch_entry_snapshot(
                result,
                str(payload["action"]),
                str(payload["path"]),
            )
            return
        if kind == "launch_run" and isinstance(result, LaunchEntryRunResult):
            self._handle_launch_run_result(result)
            return
        self._show_banner("后台任务返回了未知结果", "danger")

    def _on_task_failed(self, task_id: str, detail: str) -> None:
        context = self._task_context.pop(task_id, None)
        if context is None:
            return
        kind, payload = context
        if kind == "toggle":
            pack_id = str(payload["pack_id"])
            enabled = bool(payload["enabled"])
            self.plugin_model.reject_pack_enabled_request(pack_id, enabled)
            self.plugin_model.finish_pack_request(pack_id)
            self.plugin_page.refresh_model_state()
            self._show_banner(f"切换插件失败：{detail}", "danger")
            self._record_activity("切换插件", f"{pack_id}：{detail}", "danger")
        elif kind == "delete":
            pack_id = str(payload["pack_id"])
            name = str(payload["name"])
            self._show_banner(f"删除插件失败：{detail}", "danger")
            self._record_activity("删除插件", f"{name}（{pack_id}）：{detail}", "danger")
        elif kind == "storage_delete":
            name = str(payload["name"])
            kind_label = str(payload["kind_label"])
            self._show_banner(f"清理归档或备份失败：{detail}", "danger")
            self._record_activity(
                "清理归档与备份",
                f"{kind_label}：{name}：{detail}",
                "danger",
            )
        elif kind == "launch_entry":
            action = str(payload["action"])
            raw_path = str(payload["path"])
            action_label = "人工接入" if action == "register" else "移除人工接入"
            entry_name = Path(raw_path).name or raw_path
            self._show_banner(f"{action_label}失败：{detail}", "danger")
            self._record_activity(action_label, f"{entry_name}：{detail}", "danger")
        elif kind == "launch_run":
            raw_path = str(payload["path"])
            entry_name = Path(raw_path).name or raw_path
            self._show_banner(f"运行启动入口失败：{detail}", "danger")
            self._record_activity("运行启动入口", f"{entry_name}：{detail}", "danger")
        else:
            self._show_banner(f"刷新失败：{detail}", "danger")

    def _on_busy_changed(self, busy: bool, label: str) -> None:
        if busy:
            self.job_status.setText(f"正在{label}")
        else:
            self.job_status.setText("就绪")
        self.refresh_button.setEnabled(not busy)
        self.launch_entries_page.set_busy(busy)
        self.disabled_plugins_page.set_busy(busy)
        self.storage_page.set_busy(busy)

    def _open_pack_files(self, pack_id: str | None = None) -> None:
        if self.environment is None:
            return
        resolved_pack_id = pack_id or self._selected_pack_id()
        if resolved_pack_id is None:
            return
        self.preferred_pack_id = resolved_pack_id
        try:
            dialog = PackFilesDialog(self.environment, resolved_pack_id, self)
        except PackInstallError as exc:
            self._show_banner(f"无法打开文件配置：{exc}", "danger")
            return
        dialog.changed.connect(
            lambda pid=resolved_pack_id: self._on_pack_files_changed(pid)
        )
        dialog.exec()

    def _on_pack_files_changed(self, pack_id: str) -> None:
        self._refresh_pack_files(pack_id)
        self._record_activity(
            "保存配置",
            f"{pack_id} 的包内文件已写入并刷新账本",
            "success",
        )

    def _refresh_pack_files(self, pack_id: str) -> None:
        self.preferred_pack_id = pack_id
        snapshot = load_window_snapshot(self.config_path)
        self._apply_snapshot(snapshot)
        self.plugin_page.select_pack(pack_id)

    def _record_activity(self, action: str, detail: str, severity: str) -> None:
        self.activity_page.add_entry(action, detail, severity)
        if self.stack.currentIndex() == 6:
            self._update_page_subtitle()

    def closeEvent(self, event) -> None:
        self._closing = True
        self.task_runner.shutdown()
        super().closeEvent(event)

    def _show_profile(self, profile: Me3Profile) -> None:
        self.profile_page.show_profile(profile)
        self._apply_profile_notice(profile)

    def _show_environment_error(self, detail: str) -> None:
        self._show_environment_failure(detail)
