"""Syntax-highlighted single-line URL editor with drag-and-drop URL support."""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QKeyEvent,
    QSyntaxHighlighter,
    QTextCharFormat,
)
from PySide6.QtWidgets import QTextEdit


class _UrlHighlighter(QSyntaxHighlighter):
    """Colors URL parts: blue scheme, green host, bright path, muted tail."""

    URL_RE = re.compile(r"^(https?://)([^/?#]+)(/[^?#]*)?(\?[^#]*)?(#.*)?$", re.IGNORECASE)

    def __init__(self, document) -> None:
        super().__init__(document)
        self.fmt_scheme = QTextCharFormat()
        self.fmt_scheme.setForeground(QColor("#3A96DD"))

        self.fmt_host = QTextCharFormat()
        self.fmt_host.setForeground(QColor("#6A9955"))

        self.fmt_slash = QTextCharFormat()
        self.fmt_slash.setForeground(QColor("#4FC1FF"))

        self.fmt_path = QTextCharFormat()
        self.fmt_path.setForeground(QColor("#E6E6E6"))

        self.fmt_last_seg = QTextCharFormat()
        self.fmt_last_seg.setForeground(QColor("#9A9A9A"))

        self.fmt_query = QTextCharFormat()
        self.fmt_query.setForeground(QColor("#9CDCFE"))

    def highlightBlock(self, text: str) -> None:
        match = self.URL_RE.match(text)
        if not match:
            return
        self.setFormat(match.start(1), match.end(1) - match.start(1), self.fmt_scheme)
        self.setFormat(match.start(2), match.end(2) - match.start(2), self.fmt_host)
        if match.group(3):
            self._highlight_path(match.start(3), match.group(3))
        if match.group(4):
            self.setFormat(match.start(4), match.end(4) - match.start(4), self.fmt_query)
        if match.group(5):
            self.setFormat(match.start(5), match.end(5) - match.start(5), self.fmt_last_seg)

    def _highlight_path(self, p_start: int, path: str) -> None:
        self.setFormat(p_start, len(path), self.fmt_path)
        last_slash = path.rfind("/")
        for idx, ch in enumerate(path):
            if ch == "/":
                self.setFormat(p_start + idx, 1, self.fmt_slash)
        if 0 < last_slash < len(path) - 1:
            self.setFormat(
                p_start + last_slash + 1,
                len(path) - last_slash - 1,
                self.fmt_last_seg,
            )


class UrlLineEdit(QTextEdit):
    """Single-line syntax-highlighted URL input supporting drag-and-drop."""

    returnPressed = Signal()
    urlChanged = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setAcceptDrops(True)
        self.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTabChangesFocus(True)
        self.setFixedHeight(32)
        self.document().setDocumentMargin(2)
        self._highlighter = _UrlHighlighter(self.document())
        self.textChanged.connect(self._on_text_changed)

    def text(self) -> str:
        return self.toPlainText().replace("\r", "").replace("\n", "").strip()

    def setText(self, value: str) -> None:
        cleaned = (value or "").replace("\r", "").replace("\n", "")
        self.setPlainText(cleaned)

    def insertFromMimeData(self, source) -> None:
        if source and source.hasText():
            cleaned = source.text().replace("\r", "").replace("\n", " ").strip()
            self.insertPlainText(cleaned)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        mime = event.mimeData()
        if mime.hasUrls() or mime.hasText():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        mime = event.mimeData()
        if mime.hasUrls() and mime.urls():
            self.setText(mime.urls()[0].toString())
            event.acceptProposedAction()
            return
        if mime.hasText():
            self.setText(mime.text().strip())
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.returnPressed.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def _on_text_changed(self) -> None:
        raw = self.toPlainText()
        if "\n" in raw or "\r" in raw:
            pos = self.textCursor().position()
            self.blockSignals(True)
            self.setPlainText(raw.replace("\r", "").replace("\n", ""))
            cursor = self.textCursor()
            cursor.setPosition(min(pos, len(self.toPlainText())))
            self.setTextCursor(cursor)
            self.blockSignals(False)
        self.urlChanged.emit(self.text())
