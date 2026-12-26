"""Windows shell resources used only while building the application."""

from __future__ import annotations

import re
import struct
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (  # type: ignore[import-untyped]
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QImageWriter, QPainter
from PySide6.QtSvg import QSvgRenderer

from app import __version__


def version_info() -> VSVersionInfo:
    version = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", __version__)
    if version is None:
        raise ValueError("Expected a three-part release version.")
    number = (*map(int, version.groups()), 0)
    values = {
        "FileDescription": "yt-dlp GUI",
        "FileVersion": __version__,
        "InternalName": "yt-dlp-gui",
        "OriginalFilename": "yt-dlp-gui.exe",
        "ProductName": "YT-DLP-GUI",
        "ProductVersion": __version__,
    }
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=number, prodvers=number),
        kids=[
            StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in values.items()])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )


def render_icon(svg: Path, output: Path) -> str:
    """Build a multiresolution PNG-based ICO in PyInstaller's temporary directory."""
    renderer = QSvgRenderer(str(svg))
    if not renderer.isValid():
        raise ValueError(f"Cannot load {svg}")
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    header = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    images = bytearray()
    data_start = 6 + len(sizes) * 16
    for size in sizes:
        image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not QImageWriter(buffer, QByteArray(b"PNG")).write(image):
            raise ValueError("Could not encode the application icon.")
        data = buffer.data().data()
        # ICO represents 256 px with a zero dimension byte.
        header.extend(
            struct.pack(
                "<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), data_start + len(images)
            )
        )
        images.extend(data)
    output.write_bytes(header + images)
    return str(output)
