"""Application entry point for YT-DLP-GUI."""

from __future__ import annotations

import ctypes
import logging
import sys

from PySide6.QtWidgets import QApplication

from app.theme import DARK_STYLESHEET
from app.ui.main_window import MainWindow

logger = logging.getLogger(__name__)


def _enable_windows_dark_titlebar(window: MainWindow) -> None:
    """Apply dark titlebar on Windows 10 (build 19041+) and Windows 11."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(window.winId())
        dwm = ctypes.windll.dwmapi
        value = ctypes.c_int(1)
        for attr in (20, 19):
            res = dwm.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            )
            if res == 0:
                break
    except (AttributeError, OSError) as exc:
        logger.debug("Skipping dark titlebar styling: %s", exc)


def main() -> int:
    """Launch the YT-DLP-GUI Qt desktop application."""
    app = QApplication(sys.argv)
    app.setApplicationName("yt-dlp-gui")
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_STYLESHEET)

    window = MainWindow()
    _enable_windows_dark_titlebar(window)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
