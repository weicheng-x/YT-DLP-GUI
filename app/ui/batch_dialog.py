"""Review a list first, then apply the same editor as a single download."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QPlainTextEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.core.planner import Tools
from app.core.validation import validate_url
from app.models import DownloadRequest
from app.ui.controls import button, label
from app.ui.output_editor import OutputEditor


def split_links(raw: str) -> tuple[list[str], int, int]:
    valid = []
    seen = set()
    bad = duplicates = 0
    for line in raw.splitlines():
        tokens = line.split()
        # Also accept two copied URLs on the same line, never pieces of prose.
        if len(tokens) > 1 and any(not t.lower().startswith(("http://", "https://")) for t in tokens):
            bad += 1
            continue
        for text in tokens:
            try:
                link = validate_url(text)
            except ValueError:
                bad += 1
                continue
            if link in seen:
                duplicates += 1
                continue
            valid.append(link)
            seen.add(link)
    return valid, duplicates, bad


class BatchAddDialog(QDialog):
    settings_changed = Signal()

    def __init__(self, cfg: AppConfig, initial: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Add multiple links")
        self.resize(870, 520)
        self.setMinimumSize(720, 430)
        self.urls: list[str] = []
        self.requests: list[DownloadRequest] = []
        self.cfg = cfg
        body = QVBoxLayout(self)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(12)
        header = QHBoxLayout()
        self.back = button("←  Links", "link")
        self.back.clicked.connect(self._first)
        header.addWidget(self.back)
        self.heading = label("", "heading")
        header.addWidget(self.heading, 1)
        self.cancel = button("Cancel", "link")
        self.cancel.clicked.connect(self.reject)
        header.addWidget(self.cancel)
        body.addLayout(header)
        self.stack = QStackedWidget()
        first = QWidget()
        layout = QVBoxLayout(first)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(
            label("Paste one video link per line. Duplicate and invalid links are skipped.", "muted")
        )
        self.lines = QPlainTextEdit()
        self.lines.setAccessibleName("Links to download")
        self.lines.setPlaceholderText("https://example.org/video-1\nhttps://example.org/video-2")
        layout.addWidget(self.lines, 1)
        row = QHBoxLayout()
        self.count = label("", "muted")
        row.addWidget(self.count, 1)
        self.next = button("Choose options  →", "primary")
        row.addWidget(self.next)
        layout.addLayout(row)
        self.stack.addWidget(first)
        self.editor = OutputEditor(cfg, batch=True)
        self.stack.addWidget(self.editor)
        self.editor.submitted.connect(self._submit)
        self.editor.settings_changed.connect(self.settings_changed)
        body.addWidget(self.stack)
        self.next.clicked.connect(self._second)
        self.lines.textChanged.connect(self._refresh)
        self.lines.setPlainText(initial)
        self._refresh()
        self._first()

    def _first(self) -> None:
        self.heading.setText("Add links   ·   1 of 2")
        self.stack.setCurrentIndex(0)
        self.back.hide()
        self.lines.setFocus()

    def _refresh(self) -> None:
        self.urls, duplicates, bad = split_links(self.lines.toPlainText())
        self.count.setText(f"{len(self.urls)} ready   ·   {duplicates} duplicate   ·   {bad} invalid")
        self.next.setEnabled(bool(self.urls))

    def _second(self) -> None:
        if self.urls:
            self.back.show()
            n = len(self.urls)
            self.heading.setText(f"Options for {n} link" + ("s" if n > 1 else "") + "   ·   2 of 2")
            self.editor.submit.setText(f"Add {n} to downloads")
            self.stack.setCurrentIndex(1)
            self.editor.mode.setFocus()

    def _submit(self) -> None:
        try:
            self.requests = [self.editor.request(link) for link in self.urls]
            Tools.resolve(self.cfg).check(self.requests[0])
        except ValueError as exc:
            self.editor.show_error(str(exc))
            return
        self.accept()
