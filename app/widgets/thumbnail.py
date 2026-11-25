"""16:9 thumbnail preview widget with duration badge overlay."""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget


class ThumbnailWidget(QWidget):
    """16:9 thumbnail preview with bottom-right duration overlay badge."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        self._duration: str = ""
        self.setMinimumSize(256, 144)
        self.setFixedHeight(166)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(295, 166)

    def set_thumbnail_bytes(self, data: bytes) -> None:
        pix = QPixmap()
        self._pixmap = pix if (data and pix.loadFromData(data)) else None
        self.update()

    def set_duration(self, duration_text: str) -> None:
        self._duration = duration_text or ""
        self.update()

    def clear(self) -> None:
        self._pixmap = None
        self._duration = ""
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        rect = self.rect()
        painter.fillRect(rect, QColor("#161618"))

        if self._pixmap and not self._pixmap.isNull():
            scaled = self._pixmap.scaled(
                rect.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - rect.width()) // 2)
            sy = max(0, (scaled.height() - rect.height()) // 2)
            painter.drawPixmap(0, 0, scaled, sx, sy, rect.width(), rect.height())
        else:
            painter.setPen(QColor("#66666E"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "No Thumbnail")

        painter.setPen(QColor("#38383C"))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))

        if self._duration:
            self._paint_duration_badge(painter, rect)

    def _paint_duration_badge(self, painter: QPainter, rect: QRect) -> None:
        font = QFont(self.font())
        font.setPointSize(10)
        font.setBold(True)
        painter.setFont(font)
        fm = painter.fontMetrics()
        box_w = fm.horizontalAdvance(self._duration) + 12
        box_h = fm.height() + 4
        badge_rect = QRect(rect.right() - box_w - 6, rect.bottom() - box_h - 6, box_w, box_h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 190))
        painter.drawRoundedRect(badge_rect, 3, 3)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, self._duration)
