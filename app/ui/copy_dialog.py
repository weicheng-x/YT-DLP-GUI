"""Create a separate Windows-friendly file from an existing video."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout, QWidget

from app.core.media import TextTrack
from app.core.planner import LANGUAGES, Tools
from app.core.validation import sanitize_filename
from app.services.execution import build_copy_request
from app.services.workers import TrackProbeWorker
from app.ui.controls import (
    PLAYER_HINT,
    Browse,
    Combo,
    ShortLabel,
    button,
    divider,
    field,
    label,
    language_name,
)


class CopyDialog(QDialog):
    submitted = Signal(object)

    def __init__(self, source: Path, tools: Tools, parent: QWidget, sidecar: Path | None = None):
        super().__init__(parent)
        self.setWindowTitle("Save Windows copy")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumWidth(480)
        self.resize(540, 410)
        self.source = source
        self.tools = tools
        self.sidecar = sidecar
        self._ready = False
        self._probe: TrackProbeWorker | None = None
        self._error = ""
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(11)
        box.addWidget(label("Save a copy with switchable subtitles", "heading"))
        box.addWidget(
            label(
                "Your original stays unchanged. The new MKV copies the picture and audio and converts one text track to SRT. No download is needed.",
                "muted",
                wrap=True,
            )
        )
        box.addWidget(ShortLabel(source.name, "field", middle=True))
        self.track = Combo()
        self.track.addItem("Checking the video…")
        self.track.setEnabled(False)
        box.addWidget(field("Subtitle source", self.track))
        self.side = Browse(
            "Subtitle file", directory=False, filters="Text subtitles (*.srt *.vtt *.ass *.ssa *.ttml)"
        )
        if sidecar:
            self.side.setText(str(sidecar))
        self.language = Combo(
            [("Unspecified", "und"), *((l, c.split(".")[0]) for l, c in LANGUAGES[1:-1])]
        )
        self.language.setEditable(True)
        self.side_group = QWidget()
        fields = QHBoxLayout(self.side_group)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.addWidget(field("Subtitle file", self.side), 2)
        fields.addWidget(field("Language", self.language), 1)
        box.addWidget(self.side_group)
        self.side_group.hide()
        self.folder = Browse("Save copy to")
        self.folder.setText(str(source.parent))
        box.addWidget(field("Save copy to", self.folder))
        box.addWidget(
            ShortLabel(sanitize_filename(source.stem) + ".windows.mkv", "accent", middle=True)
        )
        self.help = label("", "muted", wrap=True)
        box.addWidget(self.help)
        box.addWidget(label(PLAYER_HINT, "muted", wrap=True))
        box.addStretch(1)
        box.addWidget(divider())
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.save = button("Save a copy", "primary")
        self.save.clicked.connect(self._submit)
        self.save.setEnabled(False)
        row.addWidget(self.save)
        box.addLayout(row)
        self.track.currentIndexChanged.connect(self._render)
        self.side.edit.textChanged.connect(self._render)
        self.folder.edit.textChanged.connect(self._render)
        self._probe = task = TrackProbeWorker(tools.ffprobe, source, parent)
        task.finished.connect(self._loaded)
        task.finished.connect(task.deleteLater)
        self.finished.connect(self._stop)
        task.start()

    @Slot()
    def _loaded(self) -> None:
        task = self._probe
        if not task:
            return
        self._probe = None
        if task.error:
            self.track.clear()
            self._error = task.error
            self._render()
            return
        self.track.clear()
        for t in task.tracks:
            codec = {"subrip": "SRT", "webvtt": "WebVTT", "mov_text": "MP4 text"}.get(
                t.codec, t.codec.upper()
            )
            caption = f"{language_name(t.language)}  ·  {codec}  ·  Track {t.index}"
            caption += "  ·  " + t.title if t.title else ""
            self.track.addItem(caption if t.supported else caption + " (image or unsupported)", t)
        self.track.addItem("Use a separate subtitle file…", "file")
        selected = next((t for t in task.tracks if t.supported), None)
        self.track.choose(selected if selected and not self.sidecar else "file")
        self._ready = True
        self.track.setEnabled(True)
        self._render()

    def _stop(self) -> None:
        if self._probe:
            self._probe.cancel()
            self._probe = None

    def _render(self) -> None:
        choice = self.track.currentData()
        side = choice == "file"
        self.side_group.setVisible(side)
        supported = isinstance(choice, TextTrack) and choice.supported
        text = "If the name exists, both copies will be kept."
        if self._error:
            text = self._error
        elif side and not self.side.text():
            text = "Choose a text subtitle file, such as SRT or WebVTT."
        elif isinstance(choice, TextTrack) and not supported:
            text = "This track cannot be converted directly. Choose a text track or a separate SRT."
        self.help.setText(text)
        self.save.setEnabled(
            self._ready and bool(self.folder.text()) and (bool(side and self.side.text()) or supported)
        )

    def _submit(self) -> None:
        track = self.track.currentData()
        embedded = isinstance(track, TextTrack)
        try:
            req = build_copy_request(
                self.source,
                Path(self.folder.text()),
                track.index if embedded else None,
                track.language if embedded else self.language.value(),
                None if embedded else Path(self.side.text()),
            )
            self.tools.check(req)
        except ValueError as exc:
            self.help.setText(str(exc))
            return
        self.submitted.emit(req)
        self.accept()
