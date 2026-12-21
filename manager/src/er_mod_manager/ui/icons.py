from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

try:
    from lucide import lucide_icon
except ImportError:  # pragma: no cover - optional GUI dependency
    lucide_icon = None


@lru_cache(maxsize=128)
def _render_icon(name: str, size: int, color: str) -> QPixmap:
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    if lucide_icon is None:
        return pixmap

    svg = lucide_icon(
        name,
        width=size * scale,
        height=size * scale,
        stroke=color,
        stroke_width="1.75",
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


def lucide_qicon(
    name: str,
    *,
    size: int = 18,
    color: str = "#aeb9c7",
    active_color: str = "#f1f5f9",
    selected_color: str = "#ffffff",
) -> QIcon:
    """Build a crisp, offline QIcon from the bundled Lucide icon database."""
    icon = QIcon()
    icon.addPixmap(
        _render_icon(name, size, color),
        QIcon.Mode.Normal,
        QIcon.State.Off,
    )
    icon.addPixmap(
        _render_icon(name, size, active_color),
        QIcon.Mode.Active,
        QIcon.State.Off,
    )
    icon.addPixmap(
        _render_icon(name, size, selected_color),
        QIcon.Mode.Normal,
        QIcon.State.On,
    )
    icon.addPixmap(
        _render_icon(name, size, selected_color),
        QIcon.Mode.Active,
        QIcon.State.On,
    )
    icon.addPixmap(
        _render_icon(name, size, selected_color),
        QIcon.Mode.Selected,
        QIcon.State.On,
    )
    return icon
