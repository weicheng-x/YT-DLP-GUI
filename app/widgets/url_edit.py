"""Single link editor. A multi-link paste opens the reviewed batch flow."""

from __future__ import annotations

import re

from PySide6.QtCore import Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QKeyEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QLineEdit

from app.icons import LINK_SVG, svg_icon
from app.theme import MUTED


class UrlLineEdit(QLineEdit):
    multi_paste = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAccessibleName("Video link")
        self.setPlaceholderText("Paste a video link or drop it here")
        self.setAcceptDrops(True)
        self.setClearButtonEnabled(True)
        self.addAction(svg_icon(LINK_SVG, MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.textEdited.connect(self._detect_multiple)

    @staticmethod
    def _multiple(value: str) -> bool:
        return (
            len(value.strip().splitlines()) > 1 or len(re.findall(r"(?i)(?:^|\s)https?://", value)) > 1
        )

    def _detect_multiple(self, text: str) -> None:
        if self._multiple(text):
            self.undo()
            self.multi_paste.emit(text)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.matches(QKeySequence.StandardKey.Paste):
            raw = QApplication.clipboard().text().strip()
            if self._multiple(raw):
                self.multi_paste.emit(raw)
            else:
                self.insert(raw)
            event.accept()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        mime = event.mimeData()
        raw = "\n".join(u.toString() for u in mime.urls()) if mime.hasUrls() else mime.text()
        if self._multiple(raw):
            self.multi_paste.emit(raw)
        else:
            self.setText(raw.strip())
        event.acceptProposedAction()
