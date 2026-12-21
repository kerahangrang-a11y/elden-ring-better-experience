from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class MetricItem(QFrame):
    """Compact summary metric used across workspace pages."""

    def __init__(self, caption: str, value: str = "0", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("metricItem")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(1)
        self.value_label = QLabel(value)
        self.value_label.setObjectName("metricValue")
        self.caption_label = QLabel(caption)
        self.caption_label.setObjectName("metricLabel")
        layout.addWidget(self.value_label)
        layout.addWidget(self.caption_label)

    def set_value(self, value: str | int) -> None:
        self.value_label.setText(str(value))


class StatusBadge(QLabel):
    """Small semantic status label whose style follows the active theme."""

    def __init__(self, text: str = "", state: str = "muted", parent=None) -> None:
        super().__init__(text, parent)
        self.setObjectName("statusBadge")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_status(text, state)

    def set_status(self, text: str, state: str) -> None:
        normalized = state if state in {"ok", "warn", "danger", "muted"} else "muted"
        self.setText(text)
        self.setProperty("state", normalized)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()
