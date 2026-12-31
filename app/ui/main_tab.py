"""The New download page. Source and output choices have separate lifetimes."""

from __future__ import annotations

from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.core.validation import sanitize_filename, validate_url
from app.icons import PLUS_SVG, RADAR_SVG, SEARCH_SVG, STOP_SVG, svg_icon
from app.models import CapturedStream, VideoInfo, format_bytes, format_duration
from app.services.capture import Candidate
from app.services.source_controller import SourceController
from app.theme import MINT
from app.ui.controls import Combo, ShortLabel, button, label
from app.ui.output_editor import OutputEditor
from app.widgets.thumbnail import ThumbnailWidget
from app.widgets.url_edit import UrlLineEdit


class MainTab(QWidget):
    batch_requested = Signal(str)
    downloads_requested = Signal()
    setup_requested = Signal()
    tools_requested = Signal()
    download_requested = Signal()
    settings_changed = Signal()

    def __init__(self, config: AppConfig):
        super().__init__()
        self.cfg = config
        self.source = SourceController(config, self)
        self._clipboard = ""
        self._message = ""
        self._state = "idle"
        self._build()
        self._wire()
        self._state_changed("idle", "")
        self._import_notice()

    def _build(self) -> None:
        self.outer = layout = QVBoxLayout(self)
        layout.setSpacing(9)
        layout.setContentsMargins(16, 11, 16, 9)
        entry = QVBoxLayout()
        entry.setSpacing(4)
        heading = QHBoxLayout()
        heading.addWidget(label("Video link", "field"))
        heading.addStretch(1)
        self.paste = button("Use copied link", "link")
        self.paste.hide()
        heading.addWidget(self.paste)
        self.multiple = button("Add multiple links", "link", PLUS_SVG)
        heading.addWidget(self.multiple)
        entry.addLayout(heading)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.url = UrlLineEdit()
        self.analyze = button(
            "Analyze", "", SEARCH_SVG, tip="Find available tracks and preview the video (Enter)"
        )
        self.sniff = button(
            "Sniff Stream",
            "sniff",
            RADAR_SVG,
            tip="Open the link in a private Firefox tab and choose a stream you can play",
        )
        for n, widget in enumerate((self.url, self.analyze, self.sniff)):
            widget.setFixedHeight(38)
            line.addWidget(widget, 1 if n == 0 else 0)
        entry.addLayout(line)
        layout.addLayout(entry)
        self.notice = QWidget()
        notice = QHBoxLayout(self.notice)
        notice.setContentsMargins(0, 0, 0, 0)
        self.notice_text = ShortLabel("", "muted")
        self.more = button("Details", "link")
        self.extend = button("Extend 60s", "link")
        self.setup = button("Firefox setup", "link")
        self.tools = button("Check tools", "link")
        notice.addWidget(self.notice_text, 1)
        for action in (self.more, self.extend, self.setup, self.tools):
            notice.addWidget(action)
        layout.addWidget(self.notice)
        self.choices = QWidget()
        candidates = QHBoxLayout(self.choices)
        candidates.setContentsMargins(0, 0, 0, 0)
        self.choice = Combo(name="Available Firefox streams")
        self.choose = button("Use stream", "primary")
        candidates.addWidget(self.choice, 1)
        candidates.addWidget(self.choose)
        self.choices.hide()
        layout.addWidget(self.choices)
        self.media = QWidget()
        media = QHBoxLayout(self.media)
        media.setContentsMargins(0, 0, 0, 0)
        media.setSpacing(12)
        self.thumbnail = ThumbnailWidget()
        media.addWidget(self.thumbnail)
        details = QVBoxLayout()
        details.setSpacing(1)
        self.ready = label("Ready to download", "accent")
        self.title = ShortLabel("", "title")
        self.meta = ShortLabel("", "muted")
        details.addWidget(self.ready)
        details.addWidget(self.title)
        details.addWidget(self.meta)
        media.addLayout(details, 1)
        self.description = button("Description", "link")
        self.clear_capture = button("Clear capture", "link")
        media.addWidget(self.description)
        media.addWidget(self.clear_capture)
        layout.addWidget(self.media)
        self.imported = QWidget()
        imported = QHBoxLayout(self.imported)
        imported.setContentsMargins(0, 0, 0, 0)
        imported.addWidget(
            label("Previous custom arguments are paused until you review them.", "warning"), 1
        )
        self.review = button("Review", "link")
        self.discard = button("Discard", "link")
        imported.addWidget(self.review)
        imported.addWidget(self.discard)
        layout.addWidget(self.imported)
        self.editor = OutputEditor(self.cfg)
        layout.addWidget(self.editor, 1)
        bottom = QHBoxLayout()
        self.footer = ShortLabel("Enter to analyze   ·   Ctrl+Enter to download", "muted")
        self.view = button("View downloads  →", "link")
        bottom.addWidget(self.footer, 1)
        bottom.addWidget(self.view)
        layout.addLayout(bottom)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        short = event.size().height() < 490
        self.outer.setSpacing(6 if short else 10)
        self.outer.setContentsMargins(
            15 if short else 18, 6 if short else 12, 15 if short else 18, 5 if short else 9
        )

    def _wire(self) -> None:
        self.url.textChanged.connect(self._edited)
        self.url.returnPressed.connect(self._analyze)
        self.url.multi_paste.connect(self.batch_requested)
        self.multiple.clicked.connect(lambda: self.batch_requested.emit(""))
        self.analyze.clicked.connect(self._analyze)
        self.sniff.clicked.connect(self._sniff)
        self.extend.clicked.connect(self.source.extend)
        self.setup.clicked.connect(self.setup_requested)
        self.tools.clicked.connect(self.tools_requested)
        self.paste.clicked.connect(self._use_clipboard)
        self.clear_capture.clicked.connect(self.clear_source)
        self.view.clicked.connect(self.downloads_requested)
        self.editor.submitted.connect(self.download_requested)
        self.editor.settings_changed.connect(self.settings_changed)
        self.editor.settings_changed.connect(self._import_notice)
        self.source.status.connect(self._state_changed)
        self.source.metadata.connect(self._metadata)
        self.source.thumbnail.connect(self.thumbnail.set_thumbnail_bytes)
        self.source.choices.connect(self._offers)
        self.choose.clicked.connect(self._choose)
        self.description.clicked.connect(self._description)
        self.more.clicked.connect(self._details)
        self.review.clicked.connect(self._review)
        self.discard.clicked.connect(self._discard)

    def _edited(self, text: str) -> None:
        if text.strip() == self.source.page:
            return
        # Quick downloads have no metadata. Their per-link options (including
        # private headers) must still be cleared when the link changes.
        try:
            validate_url(self.source.page)
        except ValueError:
            different = False
        else:
            different = True
        self.source.change(text)
        self.editor.set_source(None, new=different)
        self.thumbnail.clear()
        self.offer_clipboard("")
        self._ready()

    def _ready(self) -> None:
        try:
            validate_url(self.source.page)
            allowed = not self.source.busy
        except ValueError:
            allowed = False
        self.editor.set_ready(allowed)

    def _analyze(self) -> None:
        if self.source.busy:
            self.source.cancel()
        else:
            self.source.analyze()

    def _sniff(self) -> None:
        if self.source.busy:
            self.source.cancel()
        else:
            self.source.sniff()

    def clear_source(self) -> None:
        self.source.change(self.url.text())
        self.editor.set_source(None, new=True)
        self.thumbnail.clear()
        self._ready()

    def _state_changed(self, mode: str, text: str) -> None:
        prev = self._state
        self._state = mode
        analyzing = mode == "analyzing"
        listening = mode == "sniffing"
        self.media.setVisible(mode == "ready")
        self.notice.setVisible(mode != "ready")
        self.analyze.setText("Stop" if analyzing else "Analyze")
        self.analyze.setIcon(svg_icon(STOP_SVG if analyzing else SEARCH_SVG))
        self.analyze.setEnabled(not listening)
        self.sniff.setEnabled(not analyzing)
        self.sniff.setText("Stop capture" if listening else "Sniff Stream")
        self.sniff.setIcon(svg_icon(STOP_SVG if listening else RADAR_SVG, MINT))
        self.sniff.setToolTip(
            "Stop this Firefox session"
            if listening
            else "Open this page in a private Firefox tab to detect a playable stream"
        )
        if mode != "ready" and prev == "ready":
            self.editor.set_source(None)
            self.thumbnail.clear()
        if not listening:
            self.choices.hide()
            self.choice.clear()
        self.extend.setVisible(listening and "Connecting" not in text)
        error = mode in ("error", "capture_error")
        self._message = text
        self.more.setVisible(error)
        self.setup.setVisible(mode == "capture_error" or listening)
        self.tools.setVisible(error and "Settings" in text)
        self.notice_text.setStyleSheet(
            "color:#ffb68a" if error else "color:#7ee4ce" if listening else ""
        )
        if not text:
            text = (
                "Download now with your defaults, or analyze to choose specific tracks."
                if self.source.page
                else "Analyze a link to see available tracks, or download directly with the options below."
            )
        self.notice_text.setText(text)
        self._ready()

    def _metadata(self, info: VideoInfo, captured: CapturedStream | None) -> None:
        self.thumbnail.clear()
        self.thumbnail.set_duration(format_duration(info.duration))
        self.title.setText(info.title)
        self.ready.setText("Firefox stream ready" if captured else "Ready to download")
        bits = [info.uploader or urlsplit(self.source.page).hostname or ""]
        if info.video_formats and info.video_formats[0].height:
            bits.append(f"Up to {info.video_formats[0].height}p")
        if info.audio_formats:
            bits.append(
                f"{len(info.audio_formats)} audio track" + ("s" if len(info.audio_formats) != 1 else "")
            )
        n = len(info.subtitles)
        bits.append(
            f"{n} subtitle track" + ("s" if n != 1 else "") if n else "No separate subtitles found"
        )
        self.meta.setText("  ·  ".join(bits))
        self.description.setVisible(bool(info.description))
        self.clear_capture.setVisible(bool(captured))
        self.editor.set_source(info, captured)
        if captured:
            self.editor.filename = sanitize_filename(info.title)
            self.editor.refresh_preview()

    def _offers(self, items: tuple[Candidate, ...]) -> None:
        selected = self.choice.currentData()
        self.choice.clear()
        for c in items:
            bits = [c.kind, c.host]
            if c.hint:
                bits.append("Master playlist" if c.hint == "master" else "Possible preview")
            if c.size:
                bits.append(format_bytes(c.size))
            self.choice.addItem(f"{c.number + 1}.  " + "  ·  ".join(bits), c.number)
        self.choice.choose(selected)
        self.choices.show()

    def _choose(self) -> None:
        if self.choice.currentIndex() >= 0:
            self.source.choose(int(self.choice.currentData()))
            self.choices.hide()

    def _description(self) -> None:
        if not self.source.info:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Video description")
        dialog.resize(620, 420)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit(self.source.info.description)
        text.setReadOnly(True)
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()

    def _details(self) -> None:
        msg = QMessageBox(self)
        msg.setWindowTitle("Source details")
        msg.setTextFormat(Qt.TextFormat.PlainText)
        msg.setText(self._message)
        msg.exec()
        msg.deleteLater()

    def _import_notice(self) -> None:
        self.imported.setVisible(self.cfg.review_imported_args and bool(self.cfg.extra_args))

    def _review(self) -> None:
        self.editor.toggle.setChecked(True)
        self.editor.advanced.extra.setText(self.cfg.extra_args)
        self.editor.advanced.extra.setFocus()
        # Reviewing loads a one-off draft. Only Save or Discard changes the stored default.
        self.editor.refresh_preview()
        QTimer.singleShot(
            0,
            self,
            lambda: self.editor.left_scroll.ensureWidgetVisible(self.editor.advanced.extra, 8, 55),
        )

    def _discard(self) -> None:
        if self.editor.advanced.extra.text() == self.cfg.extra_args:
            self.editor.advanced.extra.clear()
        self.cfg.extra_args = ""
        self.cfg.review_imported_args = False
        self._import_notice()
        self.settings_changed.emit()

    def offer_clipboard(self, value: str) -> None:
        self._clipboard = value
        self.paste.setVisible(bool(value and value != self.source.page))

    def _use_clipboard(self) -> None:
        self.url.setText(self._clipboard)
        self.offer_clipboard("")
        if self.cfg.auto_analyze_clipboard:
            self.source.analyze()
