from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from er_mod_manager.paths import DEFAULT_CONFIG_PATH
from er_mod_manager.ui.main_window import MainWindow
from er_mod_manager.ui.theme import APP_STYLESHEET


def _configure_font(app: QApplication) -> None:
    windows_dir = Path(os.environ.get("WINDIR", "C:/Windows"))
    candidates = (
        windows_dir / "Fonts" / "msyh.ttc",
        windows_dir / "Fonts" / "simhei.ttf",
        windows_dir / "Fonts" / "Deng.ttf",
    )

    family: str | None = None
    for font_path in candidates:
        if not font_path.is_file():
            continue
        font_id = QFontDatabase.addApplicationFont(str(font_path))
        if font_id >= 0:
            families = QFontDatabase.applicationFontFamilies(font_id)
            if families:
                family = families[0]
                break

    font = QFont(family) if family else QFont()
    font.setPointSize(10)
    app.setFont(font)


def run(config_path: Path | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("ER Mod Manager")
    app.setStyle("Fusion")
    _configure_font(app)
    app.setStyleSheet(APP_STYLESHEET)
    window = MainWindow(
        config_path or DEFAULT_CONFIG_PATH,
        defer_initial_refresh=True,
        async_operations=True,
    )
    window.show()
    window.start_async_refresh()
    return app.exec()


def main() -> int:
    parser = argparse.ArgumentParser(description="ER Mod Manager desktop UI")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    args = parser.parse_args()
    return run(args.config)


if __name__ == "__main__":
    raise SystemExit(main())
