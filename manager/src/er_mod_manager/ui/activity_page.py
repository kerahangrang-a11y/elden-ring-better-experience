from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from er_mod_manager.ui.table_models import COLOR_DANGER, COLOR_MUTED, COLOR_OK, COLOR_WARN


class ActivityPage(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.entries: list[tuple[str, str, str]] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.empty_label = QLabel("本次会话尚未执行写操作。")
        self.empty_label.setObjectName("muted")
        layout.addWidget(self.empty_label)

        self.activity_list = QListWidget()
        self.activity_list.setObjectName("activityList")
        self.activity_list.setWordWrap(True)
        self.activity_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addWidget(self.activity_list, 1)

    def add_entry(self, action: str, detail: str, severity: str = "info") -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.entries.append((timestamp, action, detail))
        item = QListWidgetItem(f"{timestamp}    {action}\n{detail}")
        color = {
            "success": COLOR_OK,
            "warning": COLOR_WARN,
            "danger": COLOR_DANGER,
            "info": COLOR_MUTED,
        }.get(severity, COLOR_MUTED)
        item.setForeground(QColor(color))
        item.setToolTip(f"{action} · {detail}")
        self.activity_list.insertItem(0, item)
        while self.activity_list.count() > 200:
            self.activity_list.takeItem(self.activity_list.count() - 1)
        self.empty_label.hide()
