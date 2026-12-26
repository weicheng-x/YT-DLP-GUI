"""SVG icon rendering utilities for YT-DLP-GUI."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


def svg_icon(svg_body: str, color: str = "#E6E6E6", size: int = 18) -> QIcon:
    """Render an inline SVG stroke path into a crisp 2x DPI QIcon."""
    svg_xml = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round">{svg_body}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg_xml.encode("utf-8")))
    pixmap = QPixmap(QSize(size * 2, size * 2))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2.0)
    return QIcon(pixmap)


def app_icon() -> QIcon:
    """Use the same vector source as the Windows executable icon."""
    return QIcon(str(Path(__file__).with_name("assets") / "app.svg"))


SEARCH_SVG = '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>'
MONITOR_SVG = '<rect x="2" y="3" width="20" height="14" rx="2" ry="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/>'
DOWNLOAD_SVG = '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>'
STOP_SVG = '<rect x="5" y="5" width="14" height="14" rx="2"/>'
FOLDER_OPEN_SVG = '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/><polyline points="12 11 16 14 12 17"/><line x1="8" y1="14" x2="16" y2="14"/>'
REFRESH_SVG = '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>'
QUEUE_SVG = '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>'
PLUS_SVG = '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>'
RETRY_SVG = '<polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/>'
TRASH_SVG = '<polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/>'
CANCEL_SVG = '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>'
RADAR_SVG = '<path d="M12 12m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0"/><path d="M16.24 7.76a6 6 0 0 1 0 8.49"/><path d="M7.76 16.24a6 6 0 0 1 0 -8.49"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/><path d="M4.93 19.07a10 10 0 0 1 0 -14.14"/>'
SHIELD_SVG = '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>'
FILE_SVG = (
    '<path d="M14 2H5a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2V8z M14 2v6h6 M10 12l4 3-4 3z"/>'
)
CAPTION_SVG = '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M6 12h2m4 0h6M6 16h7m3 0h2"/>'
PEN_SVG = '<path d="M15 5l4 4M3 21l5-1L21 7q2-2-1-4t-4 0L4 16Z"/>'
LINK_SVG = '<path d="M9 14l6-5M7 8L5 10a5 5 0 0 0 7 7l3-3M17 16l2-2a5 5 0 0 0-7-7L9 10"/>'
RIGHT_SVG = '<path d="M9 5l7 7-7 7"/>'
DOWN_SVG = '<path d="M5 9l7 7 7-7"/>'
MORE_SVG = '<path stroke-width="4" d="M4 12h.1M12 12h.1M20 12h.1"/>'
