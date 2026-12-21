from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QColor

from er_mod_manager.adapters.me3 import EntryKind, EntryState, Me3Profile
from er_mod_manager.services.pack_files import PackFileInfo
from er_mod_manager.services.plugins import PluginDescriptor, PluginRegistry

_INVALID_INDEX = QModelIndex()

COLOR_OK = "#63c291"
COLOR_WARN = "#e2b45d"
COLOR_DANGER = "#ea7b83"
COLOR_MUTED = "#8e96a3"
COLOR_TEXT = "#d8dce2"

ENTRY_KIND_LABELS = {
    EntryKind.PACKAGE: "资源包",
    EntryKind.NATIVE: "DLL",
}

ENTRY_STATE_LABELS = {
    EntryState.OK: "正常",
    EntryState.MISSING_REQUIRED: "缺失（必需）",
    EntryState.MISSING_OPTIONAL: "缺失（可选）",
    EntryState.DISABLED: "已禁用",
}


class PluginTableModel(QAbstractTableModel):
    HEADERS = ("启用", "插件", "版本 / 协议", "状态", "配置", "来源")
    pack_enabled_requested = Signal(str, bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._plugins: tuple[PluginDescriptor, ...] = ()
        self._locked_pack_ids: frozenset[str] = frozenset()
        self._checked_overrides: dict[str, bool] = {}
        self._pending_requests: dict[str, bool] = {}

    def set_registry(
        self,
        registry: PluginRegistry,
        *,
        locked_pack_ids: frozenset[str] = frozenset(),
    ) -> None:
        self.beginResetModel()
        self._plugins = registry.plugins
        self._locked_pack_ids = locked_pack_ids
        available = {item.pack_id for item in registry.plugins}
        self._pending_requests = {
            pack_id: target
            for pack_id, target in self._pending_requests.items()
            if pack_id in available
        }
        self._checked_overrides = dict(self._pending_requests)
        self.endResetModel()

    def clear(self) -> None:
        self.set_registry(PluginRegistry(plugins=(), generated_at=""))

    def rowCount(self, parent: QModelIndex = _INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self._plugins)

    def columnCount(self, parent: QModelIndex = _INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = 0):
        if (
            role == Qt.ItemDataRole.DisplayRole
            and orientation == Qt.Orientation.Horizontal
            and 0 <= section < len(self.HEADERS)
        ):
            return self.HEADERS[section]
        return None

    def descriptor(self, row: int) -> PluginDescriptor | None:
        if 0 <= row < len(self._plugins):
            return self._plugins[row]
        return None

    def pack_id(self, row: int) -> str | None:
        descriptor = self.descriptor(row)
        return descriptor.pack_id if descriptor is not None else None

    def row_for_pack(self, pack_id: str | None) -> int:
        if pack_id is None:
            return -1
        for row, descriptor in enumerate(self._plugins):
            if descriptor.pack_id == pack_id:
                return row
        return -1

    def is_enabled(self, row: int) -> bool:
        descriptor = self.descriptor(row)
        return descriptor is not None and self._is_enabled(descriptor)

    def is_pending(self, row: int) -> bool:
        descriptor = self.descriptor(row)
        return descriptor is not None and descriptor.pack_id in self._pending_requests

    def begin_pack_request(self, pack_id: str, requested_enabled: bool) -> bool:
        row = self.row_for_pack(pack_id)
        if row < 0 or pack_id in self._pending_requests:
            return False
        descriptor = self._plugins[row]
        if self._is_locked(descriptor):
            return False
        self._pending_requests[pack_id] = requested_enabled
        self._checked_overrides[pack_id] = requested_enabled
        self._emit_pack_state_changed(row)
        return True

    def finish_pack_request(self, pack_id: str) -> bool:
        if pack_id not in self._pending_requests:
            return False
        self._pending_requests.pop(pack_id, None)
        self._checked_overrides.pop(pack_id, None)
        row = self.row_for_pack(pack_id)
        if row >= 0:
            self._emit_pack_state_changed(row)
        return True

    @property
    def effective_count(self) -> int:
        return sum(
            1
            for item in self._plugins
            if self._is_enabled(item) and item.effective_enabled
        )

    @property
    def enabled_count(self) -> int:
        return sum(1 for item in self._plugins if self._is_enabled(item))

    @property
    def error_count(self) -> int:
        return sum(1 for item in self._plugins if item.has_errors)

    def data(self, index: QModelIndex, role: int = 0):
        descriptor = self.descriptor(index.row())
        if descriptor is None or not (0 <= index.column() < len(self.HEADERS)):
            return None

        column = index.column()
        if role == Qt.ItemDataRole.CheckStateRole and column == 0:
            return (
                Qt.CheckState.Checked
                if self._is_enabled(descriptor)
                else Qt.CheckState.Unchecked
            )
        if role == Qt.ItemDataRole.DisplayRole:
            return self._display_text(descriptor, column)
        if role == Qt.ItemDataRole.ForegroundRole:
            return self._foreground(descriptor, column)
        if role == Qt.ItemDataRole.TextAlignmentRole and column == 0:
            return Qt.AlignmentFlag.AlignCenter
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(descriptor, column)
        if role == Qt.ItemDataRole.UserRole:
            return descriptor.pack_id
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        descriptor = self.descriptor(index.row())
        if (
            index.column() == 0
            and descriptor is not None
            and descriptor.pack_id not in self._pending_requests
        ):
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(
        self,
        index: QModelIndex,
        value: object,
        role: int = Qt.ItemDataRole.EditRole,
    ) -> bool:
        if (
            role != Qt.ItemDataRole.CheckStateRole
            or not index.isValid()
            or index.column() != 0
        ):
            return False
        descriptor = self.descriptor(index.row())
        if (
            descriptor is None
            or self._is_locked(descriptor)
            or descriptor.pack_id in self._pending_requests
        ):
            return False
        try:
            checked = Qt.CheckState(value) == Qt.CheckState.Checked
        except (TypeError, ValueError):
            return False
        self._checked_overrides[descriptor.pack_id] = checked
        self._emit_pack_state_changed(index.row())
        self.pack_enabled_requested.emit(descriptor.pack_id, checked)
        return True

    def reject_pack_enabled_request(self, pack_id: str, requested_enabled: bool) -> bool:
        """Drop an optimistic checkbox change if it still matches the rejected request."""
        row = self.row_for_pack(pack_id)
        if row < 0 or self._checked_overrides.get(pack_id) != requested_enabled:
            return False
        self._checked_overrides.pop(pack_id, None)
        self._emit_pack_state_changed(row)
        return True

    def _emit_pack_state_changed(self, row: int) -> None:
        first = self.index(row, 0)
        last = self.index(row, self.columnCount() - 1)
        self.dataChanged.emit(
            first,
            last,
            [
                Qt.ItemDataRole.CheckStateRole,
                Qt.ItemDataRole.DisplayRole,
                Qt.ItemDataRole.ForegroundRole,
            ],
        )

    def _is_locked(self, descriptor: PluginDescriptor) -> bool:
        return descriptor.locked or descriptor.pack_id in self._locked_pack_ids

    def _is_enabled(self, descriptor: PluginDescriptor) -> bool:
        return self._checked_overrides.get(descriptor.pack_id, descriptor.enabled)

    def _display_text(self, descriptor: PluginDescriptor, column: int) -> str:
        if column == 0:
            return ""
        if column == 1:
            return descriptor.name
        if column == 2:
            return f"{descriptor.version} · {self._plugin_kind(descriptor)}"
        if column == 3:
            return self._state_text(descriptor)
        if column == 4:
            return self._config_text(descriptor)
        if column == 5:
            return descriptor.source_file or "-"
        return ""

    def _foreground(self, descriptor: PluginDescriptor, column: int) -> QColor | None:
        if column == 3:
            if descriptor.has_errors:
                return QColor(COLOR_DANGER)
            if descriptor.pack_id in self._pending_requests:
                return QColor(COLOR_WARN)
            if self._is_enabled(descriptor) and descriptor.effective_enabled:
                return QColor(COLOR_OK)
            if self._is_enabled(descriptor):
                return QColor(COLOR_WARN)
            return QColor(COLOR_MUTED)
        if column in (2, 4, 5):
            return QColor(COLOR_MUTED)
        return None

    @staticmethod
    def _plugin_kind(descriptor: PluginDescriptor) -> str:
        if descriptor.status == "legacy":
            return "传统"
        if descriptor.status == "invalid":
            return "清单异常"
        if descriptor.activation_kind == "core":
            return "v2 核心"
        if descriptor.activation_kind == "module":
            return "v2 模块"
        return "传统"

    def _state_text(self, descriptor: PluginDescriptor) -> str:
        if descriptor.pack_id in self._pending_requests:
            return "处理中"
        if descriptor.has_errors:
            return "异常"
        if not self._is_enabled(descriptor):
            return "已停用"
        if descriptor.effective_enabled:
            return "已生效"
        return "未生效"

    def _config_text(self, descriptor: PluginDescriptor) -> str:
        if descriptor.status == "legacy":
            return "传统格式"
        if not descriptor.config_files:
            return "无配置"
        if descriptor.schema_ready:
            return f"{descriptor.config_count} 项 · Schema"
        return f"{descriptor.config_count} 项 · 缺 Schema"

    def _tooltip(self, descriptor: PluginDescriptor, column: int) -> str:
        if column == 0:
            if self._is_locked(descriptor):
                return "固定启用的核心例外"
            if descriptor.pack_id in self._pending_requests:
                return "正在应用更改"
            return "勾选启用，取消勾选时安全移出加载"
        if column == 1:
            runtime = "已登记运行时" if descriptor.runtime_path else "无独立运行时"
            return f"{descriptor.name}\nID：{descriptor.pack_id}\n{runtime}"
        if column == 2:
            details = [f"版本：{descriptor.version}", f"类型：{self._plugin_kind(descriptor)}"]
            if descriptor.activation_id:
                details.append(f"激活 ID：{descriptor.activation_id}")
            if descriptor.requires_core:
                details.append(f"依赖核心：{descriptor.requires_core}")
            return "\n".join(details)
        if column == 3:
            if not descriptor.diagnostics:
                return self._state_text(descriptor)
            return "\n".join(
                f"{item.severity.upper()} {item.code}: {item.message}"
                for item in descriptor.diagnostics
            )
        if column == 4:
            if not descriptor.config_files:
                return "该包没有声明插件配置文件"
            lines = []
            for config in descriptor.config_files:
                schema = "Schema 就绪" if config.schema is not None else "缺少 Schema"
                lines.append(f"{config.path}\n  {config.name} · {schema}")
            return "\n".join(lines)
        if column == 5:
            if not descriptor.source_file:
                return descriptor.pack_id
            if descriptor.source_sha256:
                return f"{descriptor.source_file}\nSHA-256：{descriptor.source_sha256}"
            return descriptor.source_file
        return ""


class PluginFilterProxyModel(QSortFilterProxyModel):
    """Search and status filter for the plugin workspace."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._search_text = ""
        self._status_filter = "all"
        self.setDynamicSortFilter(True)

    def set_search_text(self, text: str) -> None:
        normalized = text.strip().casefold()
        if normalized == self._search_text:
            return
        self.beginFilterChange()
        self._search_text = normalized
        self.endFilterChange()

    def set_status_filter(self, status: str) -> None:
        normalized = status if status in {"all", "enabled", "disabled", "error"} else "all"
        if normalized == self._status_filter:
            return
        self.beginFilterChange()
        self._status_filter = normalized
        self.endFilterChange()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        source = self.sourceModel()
        if not isinstance(source, PluginTableModel):
            return True
        descriptor = source.descriptor(source_row)
        if descriptor is None:
            return False
        status_matches = {
            "all": True,
            "enabled": source.is_enabled(source_row),
            "disabled": not source.is_enabled(source_row),
            "error": descriptor.has_errors,
        }[self._status_filter]
        if not status_matches:
            return False
        if not self._search_text:
            return True
        haystack = "\n".join(
            (
                descriptor.name,
                descriptor.pack_id,
                descriptor.version,
                descriptor.source_file or "",
                descriptor.activation_id,
                " ".join(item.path for item in descriptor.config_files),
                " ".join(item.code for item in descriptor.diagnostics),
                " ".join(descriptor.capabilities),
            )
        ).casefold()
        return self._search_text in haystack

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        source = self.sourceModel()
        if isinstance(source, PluginTableModel) and left.column() == 0:
            return int(source.is_enabled(left.row())) < int(source.is_enabled(right.row()))
        left_value = left.data(Qt.ItemDataRole.UserRole + 1) or left.data() or ""
        right_value = right.data(Qt.ItemDataRole.UserRole + 1) or right.data() or ""
        return str(left_value).casefold() < str(right_value).casefold()


class EntryFilterProxyModel(QSortFilterProxyModel):
    """Text filter for profile entries."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._search_text = ""
        self.setDynamicSortFilter(True)

    def set_search_text(self, text: str) -> None:
        normalized = text.strip().casefold()
        if normalized == self._search_text:
            return
        self.beginFilterChange()
        self._search_text = normalized
        self.endFilterChange()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        if not self._search_text:
            return True
        source = self.sourceModel()
        if source is None:
            return True
        values: list[str] = []
        for column in range(source.columnCount()):
            value = source.index(source_row, column, source_parent).data()
            if value is not None:
                values.append(str(value))
        return self._search_text in " ".join(values).casefold()


class EntryTableModel(QAbstractTableModel):
    HEADERS = ("类型", "标识", "状态", "可选", "提前加载", "路径")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._entries = ()

    def set_profile(self, profile: Me3Profile) -> None:
        self.beginResetModel()
        self._entries = profile.entries
        self.endResetModel()

    def clear(self) -> None:
        self.beginResetModel()
        self._entries = ()
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = _INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self._entries)

    def columnCount(self, parent: QModelIndex = _INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = 0):
        if (
            role == Qt.ItemDataRole.DisplayRole
            and orientation == Qt.Orientation.Horizontal
            and 0 <= section < len(self.HEADERS)
        ):
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = 0):
        if not index.isValid() or not (0 <= index.row() < len(self._entries)):
            return None
        entry = self._entries[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return ENTRY_KIND_LABELS[entry.kind]
            if column == 1:
                return entry.identifier
            if column == 2:
                return ENTRY_STATE_LABELS[entry.state]
            if column == 3:
                return "是" if entry.optional else "否"
            if column == 4:
                return ("是" if entry.load_early else "否") if entry.kind is EntryKind.NATIVE else "-"
            if column == 5:
                return entry.raw_path
        if role == Qt.ItemDataRole.ForegroundRole:
            if column == 2:
                return QColor(self._state_color(entry.state))
            if column in (0, 3, 4):
                return QColor(COLOR_MUTED)
        if role == Qt.ItemDataRole.TextAlignmentRole and column in (3, 4):
            return Qt.AlignmentFlag.AlignCenter
        if role == Qt.ItemDataRole.ToolTipRole:
            return str(entry.resolved_path)
        return None

    @staticmethod
    def _state_color(state: EntryState) -> str:
        if state is EntryState.OK:
            return COLOR_OK
        if state is EntryState.MISSING_REQUIRED:
            return COLOR_DANGER
        if state is EntryState.MISSING_OPTIONAL:
            return COLOR_WARN
        return COLOR_MUTED


class PackFileTableModel(QAbstractTableModel):
    HEADERS = ("文件", "状态", "大小")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._files: tuple[PackFileInfo, ...] = ()

    def set_files(self, files: tuple[PackFileInfo, ...]) -> None:
        self.beginResetModel()
        self._files = files
        self.endResetModel()

    def clear(self) -> None:
        self.set_files(())

    def rowCount(self, parent: QModelIndex = _INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self._files)

    def columnCount(self, parent: QModelIndex = _INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = 0):
        if (
            role == Qt.ItemDataRole.DisplayRole
            and orientation == Qt.Orientation.Horizontal
            and 0 <= section < len(self.HEADERS)
        ):
            return self.HEADERS[section]
        return None

    def info(self, row: int) -> PackFileInfo | None:
        if 0 <= row < len(self._files):
            return self._files[row]
        return None

    def data(self, index: QModelIndex, role: int = 0):
        info = self.info(index.row())
        if info is None or not (0 <= index.column() < len(self.HEADERS)):
            return None
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return info.path
            if column == 1:
                return info.status
            if column == 2:
                return format_file_size(info.size)
        if role == Qt.ItemDataRole.ForegroundRole:
            if column == 1:
                return QColor(file_status_color(info))
            if column == 2:
                return QColor(COLOR_MUTED)
        if role == Qt.ItemDataRole.ToolTipRole:
            details = [str(info.location), info.status]
            if info.sha256:
                details.append(f"SHA-256：{info.sha256}")
            return "\n".join(details)
        if role == Qt.ItemDataRole.UserRole + 1 and column == 0:
            return info.path.casefold()
        return None


class PackFileFilterProxyModel(QSortFilterProxyModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._search_text = ""
        self._status_filter = "all"
        self.setDynamicSortFilter(True)

    def set_search_text(self, text: str) -> None:
        normalized = text.strip().casefold()
        if normalized == self._search_text:
            return
        self.beginFilterChange()
        self._search_text = normalized
        self.endFilterChange()

    def set_status_filter(self, status: str) -> None:
        normalized = (
            status if status in {"all", "modified", "readonly", "missing"} else "all"
        )
        if normalized == self._status_filter:
            return
        self.beginFilterChange()
        self._status_filter = normalized
        self.endFilterChange()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        source = self.sourceModel()
        if not isinstance(source, PackFileTableModel):
            return True
        info = source.info(source_row)
        if info is None:
            return False
        status_matches = {
            "all": True,
            "modified": info.modified,
            "readonly": not info.editable,
            "missing": not info.exists,
        }[self._status_filter]
        if not status_matches:
            return False
        if not self._search_text:
            return True
        return self._search_text in info.path.casefold()


def format_file_size(size: int | None) -> str:
    if size is None:
        return "-"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KiB"
    return f"{size / (1024 * 1024):.2f} MiB"


def file_status_color(info: PackFileInfo) -> str:
    if not info.exists:
        return COLOR_DANGER
    if not info.ledger_matches:
        return COLOR_WARN
    if info.modified:
        return COLOR_OK
    if not info.editable:
        return COLOR_MUTED
    return COLOR_TEXT
