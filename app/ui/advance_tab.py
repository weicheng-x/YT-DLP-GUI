"""Optional, per-download controls shared by single downloads and batches."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.constants import CONTAINERS
from app.core.arguments import ArgumentReview
from app.core.validation import contains_secrets
from app.models import VideoInfo
from app.ui.controls import Combo, button, divider, field, label


class AdvancedOptions(QWidget):
    changed = Signal()
    save_requested = Signal(str)
    use_custom = Signal()
    keep_form = Signal()

    def __init__(self, batch: bool = False):
        super().__init__()
        self.batch = batch
        self.allow_format = False
        self._forced = False
        self._preferred = "mkv"
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        self.container = Combo((c.upper() if c != "auto" else "Automatic", c) for c in CONTAINERS)
        self.speed = Combo(
            (
                ("Unlimited", ""),
                ("500 KiB/s", "500K"),
                ("1 MiB/s", "1M"),
                ("4 MiB/s", "4M"),
                ("10 MiB/s", "10M"),
            )
        )
        self.speed.setEditable(True)
        self.speed.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.speed.setToolTip("Choose a preset or enter a limit such as 750K or 3M.")
        self.video = Combo()
        self.audio = Combo()
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(7)
        for i, (name, widget) in enumerate(
            (
                ("Container", self.container),
                ("Speed limit", self.speed),
                ("Video track", self.video),
                ("Audio track", self.audio),
            )
        ):
            grid.addWidget(field(name, widget), i // 2, i % 2)
            grid.setColumnStretch(i % 2, 1)
        layout.addLayout(grid)
        self.container_hint = label("", "muted", wrap=True)
        layout.addWidget(self.container_hint)
        self.thumbnail = QCheckBox("Save the thumbnail")
        self.automatic = QCheckBox("Include auto-generated captions")
        layout.addWidget(self.thumbnail)
        layout.addWidget(self.automatic)
        self.clip = QCheckBox("Save a clip")
        layout.addWidget(self.clip)
        self.times = QWidget()
        time_box = QVBoxLayout(self.times)
        time_box.setContentsMargins(0, 0, 0, 0)
        times = QHBoxLayout()
        self.start = QLineEdit()
        self.start.setPlaceholderText("00:00")
        self.end = QLineEdit()
        self.end.setPlaceholderText("End of video")
        times.addWidget(field("Start (mm:ss)", self.start))
        times.addWidget(field("End (mm:ss)", self.end))
        time_box.addLayout(times)
        self.accurate = QCheckBox("Precise cuts (re-encodes video)")
        time_box.addWidget(self.accurate)
        self.cut_help = label(
            "Fast cuts can include a few extra seconds near a keyframe.", "muted", wrap=True
        )
        time_box.addWidget(self.cut_help)
        layout.addWidget(self.times)
        self.times.hide()
        self.clip.toggled.connect(self.times.setVisible)
        self.accurate.toggled.connect(self.cut_help.setHidden)
        layout.addWidget(divider())
        self.extra = QLineEdit()
        self.extra.setObjectName("code")
        self.extra.setPlaceholderText("Optional   ·   e.g. --retries 5")
        self.extra.setClearButtonEnabled(True)
        layout.addWidget(field("Custom yt-dlp arguments", self.extra))
        self.scope = label("", "muted", wrap=True)
        layout.addWidget(self.scope)
        self.issue = label("", "warning", wrap=True)
        layout.addWidget(self.issue)
        self.keep = button("Keep visible settings", "link")
        self.use = button("Use custom settings", "link")
        layout.addWidget(self.keep)
        layout.addWidget(self.use)
        self.keep.clicked.connect(self.keep_form)
        self.use.clicked.connect(self.use_custom)
        self.save = button("Save arguments as default", "link")
        self.save.clicked.connect(lambda: self.save_requested.emit(self.extra.text().strip()))
        layout.addWidget(self.save)
        self.extra.textChanged.connect(self._clear_confirmation)
        self.extra.textChanged.connect(self.changed)
        for edit in (self.start, self.end):
            edit.textChanged.connect(self.changed)
        for combo in (self.video, self.audio, self.container):
            combo.currentIndexChanged.connect(self.changed)
        self.speed.currentTextChanged.connect(self.changed)
        for box in (self.accurate, self.automatic, self.clip, self.thumbnail):
            box.toggled.connect(self.changed)

    def _clear_confirmation(self) -> None:
        self.allow_format = False

    def load(self, cfg: AppConfig) -> None:
        self.set_container(cfg.default_container)
        self.set_rate(cfg.rate_limit)
        self.automatic.setChecked(cfg.include_auto)
        self.extra.setText("" if cfg.review_imported_args else cfg.extra_args)
        self.reset_job()

    def set_container(self, fmt: str) -> None:
        self._preferred = fmt
        if not self._forced:
            self.container.choose(fmt)

    def sync_container(self, mode: str, captions: str) -> None:
        forced = "auto" if mode in ("audio", "subtitle") else "mkv" if captions == "windows" else ""
        if not self._forced:
            self._preferred = self.container.value()
        self._forced = bool(forced)
        self.container.choose(forced or self._preferred)

    def set_rate(self, rate: str) -> None:
        if self.speed.findData(rate) >= 0:
            self.speed.choose(rate)
        else:
            self.speed.setEditText(rate)

    def reset_job(self) -> None:
        self.clip.setChecked(False)
        self.start.clear()
        self.end.clear()
        self.accurate.setChecked(False)
        self.thumbnail.setChecked(False)
        self.allow_format = False

    def set_tracks(self, info: VideoInfo | None) -> None:
        for combo, tracks in (
            (self.video, info.video_formats if info else []),
            (self.audio, info.audio_formats if info else []),
        ):
            combo.clear()
            combo.addItem("Automatic" if info or self.batch else "Analyze to choose", "")
            for track in tracks:
                combo.addItem(
                    " ".join(track.display_label().split()) + " · " + track.format_id, track.format_id
                )

    def refresh(
        self,
        mode: str,
        captions: str,
        has_info: bool,
        review: ArgumentReview | None,
        issue: str,
        default_args: str,
    ) -> None:
        video = mode in ("combined", "video")
        self.video.setEnabled(video and has_info and not self.allow_format)
        self.audio.setEnabled(mode in ("combined", "audio") and has_info and not self.allow_format)
        self.container.setEnabled(video and captions != "windows")
        self.automatic.setEnabled(captions != "off" and mode != "audio")
        self.accurate.setEnabled(video)
        note = ""
        if video and captions == "windows":
            note = "Windows captions use MKV. Choose Separate SRT for MP4."
        elif self.allow_format:
            note = "The custom format determines which tracks are downloaded."
        self.container_hint.setVisible(bool(note))
        self.container_hint.setText(note)
        text = self.extra.text().strip()
        secret = contains_secrets(text)
        saved = bool(text and text == default_args)
        scope = (
            "These options apply to this batch only."
            if self.batch
            else "These options apply to this download only."
        )
        if secret:
            scope = "Private options stay in this session and cannot be saved as defaults."
        elif saved:
            scope = "Using your saved arguments. Edit them here for this request."
        self.scope.setText(scope)
        self.save.setVisible(not secret and not saved and bool(text or default_args))
        self.save.setText("Save arguments as default" if text else "Remove saved arguments")
        self.issue.setVisible(bool(issue))
        self.issue.setText(issue)
        conflict = bool(review and review.conflict)
        self.keep.setVisible(conflict)
        self.use.setVisible(conflict)
        if review:
            change = "Use custom settings"
            if review.container and review.container != "mkv" and captions == "windows":
                change = "Use " + review.container.upper() + " + separate SRT"
            elif review.format_override:
                change = "Use custom quality and tracks"
            self.use.setText(change)
