"""Application entry point for YT-DLP-GUI."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import tempfile

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app import __version__
from app.config import AppConfig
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
            res = dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
            if res == 0:
                break
    except (AttributeError, OSError) as exc:
        logger.debug("Skipping dark titlebar styling: %s", exc)


def _smoke_test(app: QApplication) -> int:
    """Exercise the packaged UI and SVG plugin without opening a window or probing user tools."""
    with tempfile.TemporaryDirectory(prefix="yt-gui-check-") as settings:
        os.environ["YT_DLP_GUI_CONFIG_DIR"] = settings
        window = MainWindow(AppConfig(), probe=False)
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.show()
        valid = __version__ in window.windowTitle() and not window.windowIcon().pixmap(32).isNull()
        for index in range(3):
            window.tabs.setCurrentIndex(index)
            app.processEvents()
            valid = valid and window.pages.currentIndex() == index and not window.grab().isNull()
        return 0 if window.close() and valid and AppConfig.config_file_path().exists() else 1


def main() -> int:
    """Launch the YT-DLP-GUI Qt desktop application."""
    app = QApplication(sys.argv)
    app.setApplicationName("yt-dlp-gui")
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_STYLESHEET)

    if sys.argv[1:] == ["--smoke-test"]:
        return _smoke_test(app)

    window = MainWindow()
    _enable_windows_dark_titlebar(window)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
