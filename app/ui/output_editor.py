"""Single editor used for analyzed, quick and batch requests."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.core.arguments import ArgumentReview, review_arguments
from app.core.planner import (
    CAPTIONS,
    LANGUAGES,
    MODES,
    QUALITY,
    DownloadOptions,
    matching_subtitles,
    plan_download,
)
from app.core.preview import preview
from app.core.validation import sanitize_filename
from app.icons import (
    CAPTION_SVG,
    DOWN_SVG,
    DOWNLOAD_SVG,
    FILE_SVG,
    PEN_SVG,
    RIGHT_SVG,
    SHIELD_SVG,
    svg_icon,
)
from app.models import CapturedStream, DownloadRequest, SubtitleFormat, VideoInfo
from app.theme import MINT, MUTED
from app.ui.advance_tab import AdvancedOptions
from app.ui.controls import (
    Browse,
    Combo,
    ShortLabel,
    button,
    divider,
    field,
    label,
    language_name,
    panel,
    scroll,
)

_HELP = {
    "windows": "SRT in an MKV. In Media Player, choose a language under Subtitles next to volume.",
    "original": "Keep the source subtitle format where supported. Some players may hide this track.",
    "burn": "Permanent text on the picture. Slower because the video is re-encoded.",
    "separate": "Save an SRT alongside the video. Open it from the player’s subtitles menu.",
    "external": "Save the original subtitle file alongside the video.",
    "off": "No subtitle files will be downloaded.",
}


class OutputEditor(QWidget):
    submitted = Signal()
    settings_changed = Signal()

    def __init__(self, config: AppConfig, *, batch: bool = False):
        super().__init__()
        self.cfg = config
        self.batch = batch
        self.info: VideoInfo | None = None
        self.capture: CapturedStream | None = None
        self.filename = ""
        self._busy = True
        self._allowed = batch
        self._review: ArgumentReview | None = None
        self._last_mode = ""
        self._video_caption = config.caption_mode
        self._density = ""
        self._language = ""
        self._refreshing = False
        self._make_ui()
        self.reset()

    def _make_ui(self) -> None:
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        left, self.left_layout = panel(13, 8)
        form = self.left_layout
        top = QHBoxLayout()
        top.addWidget(label("Download options", "heading"))
        top.addStretch(1)
        self.reset_btn = button("Reset", "link", tip="Restore your saved defaults for this request")
        self.reset_btn.clicked.connect(self.reset)
        top.addWidget(self.reset_btn)
        form.addLayout(top)
        self.mode = Combo(MODES)
        self.quality = Combo(QUALITY)
        self.captions = Combo(CAPTIONS)
        self.language = Combo(LANGUAGES)
        self.grid = grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(7)
        grid.setHorizontalSpacing(10)
        for i, (name, combo) in enumerate(
            (
                ("Save as", self.mode),
                ("Quality", self.quality),
                ("Subtitles", self.captions),
                ("Language", self.language),
            )
        ):
            grid.addWidget(field(name, combo), i // 2, i % 2)
            grid.setColumnStretch(i % 2, 1)
            combo.currentIndexChanged.connect(self._refresh)
        form.addLayout(grid)
        self.hint = label("", "tip", wrap=True)
        form.addWidget(self.hint)
        self.sidecar = QCheckBox()
        self.sidecar.toggled.connect(self._refresh)
        form.addWidget(self.sidecar)
        form.addWidget(divider())
        toggle = QHBoxLayout()
        self.toggle = button("Advanced", "plain", RIGHT_SVG)
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._expand)
        toggle.addWidget(self.toggle)
        self.advanced_hint = ShortLabel("", "muted")
        self.advanced_hint.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        toggle.addWidget(self.advanced_hint, 1)
        form.addLayout(toggle)
        self.advanced = AdvancedOptions(self.batch)
        self.advanced.changed.connect(self._refresh)
        self.advanced.automatic.toggled.connect(self._auto_changed)
        self.advanced.save_requested.connect(self._save_args)
        self.advanced.keep_form.connect(self._remove_conflicts)
        self.advanced.use_custom.connect(self._apply_custom)
        self.advanced.hide()
        form.addWidget(self.advanced)
        form.addStretch(1)
        self.left_scroll = scroll(left)
        row.addWidget(self.left_scroll, 56)

        self.right, self.card = panel(13, 9)
        card = self.card
        summary = QWidget()
        self.body = body = QVBoxLayout(summary)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(9)
        files = QHBoxLayout()
        files.addWidget(label("Your files", "heading"))
        files.addStretch(1)
        self.rename = button(
            "Rename", "link", PEN_SVG, tip="Edit the filename without the file extension"
        )
        self.rename.setVisible(not self.batch)
        self.rename.clicked.connect(self._rename)
        files.addWidget(self.rename)
        body.addLayout(files)
        self.file_row, self.output_name, self.detail, _ = self._file_item(FILE_SVG)
        self.sub_row, self.sub_name, self.sub_detail, self.sub_icon = self._file_item(CAPTION_SVG)
        self.sub_detail.setText("Separate subtitles")
        body.addWidget(self.file_row)
        body.addWidget(self.sub_row)
        body.addWidget(divider())
        self.folder = Browse("Save to", placeholder="Choose a download folder")
        body.addWidget(field("Save to", self.folder))
        policy = QHBoxLayout()
        icon = label()
        icon.setPixmap(svg_icon(SHIELD_SVG, MUTED).pixmap(16, 16))
        policy.addWidget(icon)
        self.collision = Combo(
            (
                ("Keep both if the name exists", "keep"),
                ("Skip existing files", "skip"),
                ("Ask before replacing", "ask"),
            ),
            "If a file already exists",
        )
        policy.addWidget(self.collision, 1)
        body.addLayout(policy)
        body.addStretch(1)
        self.summary_scroll = scroll(summary)
        card.addWidget(self.summary_scroll, 1)
        self.note = label("", "warning", wrap=True)
        card.addWidget(self.note)
        self.problem = label("", "error", wrap=True)
        self.problem.hide()
        card.addWidget(self.problem)
        self.submit = button(
            "Download" if not self.batch else "Add to downloads", "primary", DOWNLOAD_SVG
        )
        self.submit.setFixedHeight(40)
        self.submit.clicked.connect(self.submitted)
        card.addWidget(self.submit)
        self.folder.edit.textChanged.connect(self._refresh)
        self.collision.currentIndexChanged.connect(self._refresh)
        row.addWidget(self.right, 44)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        h = event.size().height()
        density = "compact" if h < 310 else "normal" if h < 385 else "roomy"
        if density == self._density:
            return
        self._density = density
        margin, gap = {"compact": (9, 5), "normal": (14, 10), "roomy": (19, 15)}[density]
        for card in (self.left_layout, self.card):
            card.setContentsMargins(margin, margin, margin, margin)
            card.setSpacing(gap)
        compact = density == "compact"
        self.body.setSpacing(4 if compact else gap)
        self.sub_detail.setVisible(not compact)
        self.sub_icon.setFixedHeight(20 if compact else 36)
        self.grid.setVerticalSpacing(gap)
        self.grid.setHorizontalSpacing(max(10, gap))
        self.grid.setContentsMargins(0, 0, 0, 0)

    @staticmethod
    def _file_item(svg: str) -> tuple[QWidget, ShortLabel, ShortLabel, QLabel]:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(9)
        icon = label("", "fileIcon")
        icon.setFixedSize(33, 36)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setPixmap(svg_icon(svg, MINT).pixmap(18, 18))
        row.addWidget(icon)
        lines = QVBoxLayout()
        lines.setSpacing(2)
        name = ShortLabel("", "field", middle=True)
        detail = ShortLabel("", "muted")
        lines.addWidget(name)
        lines.addWidget(detail)
        row.addLayout(lines, 1)
        return box, name, detail, icon

    def _expand(self, expanded: bool) -> None:
        self.advanced.setVisible(expanded)
        self._refresh()
        self.toggle.setIcon(svg_icon(DOWN_SVG if expanded else RIGHT_SVG, size=16))
        if expanded:
            QTimer.singleShot(
                0, self, lambda: self.left_scroll.verticalScrollBar().setValue(self.toggle.y() - 6)
            )
        else:
            self.left_scroll.verticalScrollBar().setValue(0)

    def _rename(self) -> None:
        current = self.filename or (self.info.title if self.info else "")
        name, ok = QInputDialog.getText(
            self, "Rename download", "Filename without extension (blank for automatic)", text=current
        )
        if ok:
            name = name.strip()
            fmt = "." + self.options().output_format
            if name.lower().endswith(fmt):
                name = name[: -len(fmt)]
            self.filename = sanitize_filename(name) if name.strip() else ""
            self._refresh()

    def reset(self) -> None:
        self._busy = True
        self.filename = ""
        self.mode.choose("combined")
        self._last_mode = ""
        self._quality_items()
        self.quality.choose(self.cfg.default_quality)
        self._video_caption = self.cfg.caption_mode
        self.captions.choose(self._video_caption)
        self._language = self.cfg.preferred_sub_langs
        self.sidecar.setChecked(self.cfg.keep_external_subtitles)
        self.folder.setText(self.cfg.resolved_output_dir())
        self.collision.choose(self.cfg.collision)
        self.advanced.load(self.cfg)
        self.advanced.set_tracks(self.info)
        self._populate_languages()
        self.toggle.setChecked(False)
        self._busy = False
        self._refresh()

    def set_source(
        self, info: VideoInfo | None, capture: CapturedStream | None = None, *, new: bool = False
    ) -> None:
        self._busy = True
        if new:
            self.filename = ""
            self.advanced.reset_job()
            self.advanced.extra.setText("" if self.cfg.review_imported_args else self.cfg.extra_args)
            self._language = self.cfg.preferred_sub_langs
        elif self.language.currentIndex() >= 0:
            self._language = self.options().language
        self.info = info
        self.capture = capture
        self.advanced.set_tracks(info)
        self._populate_languages()
        self._busy = False
        self._refresh()

    def _populate_languages(self) -> None:
        self.language.clear()
        pref = self._language or "auto"
        if self.info and self.info.subtitles:
            for track in self.info.subtitles:
                name = language_name(track.lang, track.name)
                if track.is_auto:
                    name += " (auto-generated)"
                self.language.addItem(name, track)
            self.language.addItem("All manual tracks", LANGUAGES[-1][1])
            matches = matching_subtitles(self.info.subtitles, pref, self.advanced.automatic.isChecked())
            if pref == LANGUAGES[-1][1]:
                self.language.choose(pref)
            elif "," in pref or pref == "all" or len(matches) > 1:
                # Keep multi-language preferences intact after Analyze.
                name = next((label for label, code in LANGUAGES if code == pref), pref)
                self.language.addItem(name, pref)
                self.language.choose(pref)
            elif matches:
                self.language.choose(matches[0])
            else:
                self.language.insertItem(0, "No match · " + pref, pref)
                self.language.setCurrentIndex(0)
        else:
            for name, code in LANGUAGES:
                self.language.addItem(name, code)
            if self.language.findData(pref) < 0:
                self.language.addItem(pref, pref)
            self.language.choose(pref)

    def _auto_changed(self) -> None:
        if self._busy or not self.info or isinstance(self.language.currentData(), SubtitleFormat):
            return
        self._busy = True
        self._language = self.language.value() or "auto"
        self._populate_languages()
        self._busy = False
        self._refresh()

    def _quality_items(self) -> None:
        mode = self.mode.value()
        if mode == self._last_mode:
            return
        old = self._last_mode
        self._last_mode = mode
        if old in ("combined", "video"):
            self._video_caption = self.captions.value()
        self.captions.choose(
            "off" if mode == "audio" else "separate" if mode == "subtitle" else self._video_caption
        )
        if mode in ("combined", "video") and old in ("combined", "video"):
            return
        self.quality.clear()
        values = (
            (("Best available", "best"), ("Up to 128 kbps", "medium"))
            if mode == "audio"
            else (("SRT text", "best"),)
            if mode == "subtitle"
            else QUALITY
        )
        for name, code in values:
            self.quality.addItem(name, code)
        self.quality.choose(self.cfg.default_quality)
        if mode == "audio":
            self.quality.choose("best")

    def options(self) -> DownloadOptions:
        a = self.advanced
        mode = self.mode.value()
        video = mode in ("combined", "video")
        captions = self.captions.value() if video else "off" if mode == "audio" else "separate"
        selected = self.language.currentData()
        sub = selected if isinstance(selected, SubtitleFormat) and captions != "off" else None
        lang = sub.lang if sub else (selected if isinstance(selected, str) else "auto")
        return DownloadOptions(
            folder=self.folder.text(),
            name=self.filename,
            mode=mode,
            quality=self.quality.value() if video else "best",
            audio_quality=self.quality.value() if mode == "audio" else "best",
            captions=captions,
            language=lang,
            subtitle=sub,
            sidecar=self.sidecar.isChecked() and captions in ("windows", "original"),
            include_auto=a.automatic.isChecked() and lang != LANGUAGES[-1][1],
            container=a.container.value(),
            video_id=a.video.value() if video else "",
            audio_id=a.audio.value() if mode in ("combined", "audio") else "",
            rate=a.speed.value(),
            clip=a.clip.isChecked(),
            start=a.start.text().strip(),
            end=a.end.text().strip(),
            force_keyframes=video and a.accurate.isChecked(),
            thumbnail=a.thumbnail.isChecked(),
            extra=a.extra.text().strip(),
            allow_format=a.allow_format,
            collision=self.collision.value(),
        )

    def request(self, url: str) -> DownloadRequest:
        return plan_download(self.cfg, self.options(), url, self.info, self.capture)

    def apply_default(self, key: str) -> None:
        cfg = self.cfg
        if key == "default_output_dir":
            self.folder.setText(cfg.resolved_output_dir())
        elif key == "default_container":
            self.advanced.set_container(cfg.default_container)
        elif key == "default_quality" and self.mode.value() != "audio":
            self.quality.choose(cfg.default_quality)
        elif key == "caption_mode":
            self._video_caption = cfg.caption_mode
            if self.mode.value() in ("combined", "video"):
                self.captions.choose(cfg.caption_mode)
        elif key == "include_auto":
            self.advanced.automatic.setChecked(cfg.include_auto)
        elif key == "keep_external_subtitles":
            self.sidecar.setChecked(cfg.keep_external_subtitles)
        elif key == "preferred_sub_langs":
            self._language = cfg.preferred_sub_langs
            self._busy = True
            self._populate_languages()
            self._busy = False
        elif key == "collision":
            self.collision.choose(cfg.collision)
        elif key == "rate_limit":
            self.advanced.set_rate(cfg.rate_limit)
        elif key == "extra_args":
            self.advanced.extra.setText("" if cfg.review_imported_args else cfg.extra_args)
        self._refresh()

    def refresh_preview(self) -> None:
        self._refresh()

    def set_ready(self, allowed: bool) -> None:
        self._allowed = allowed
        self._refresh()

    def show_error(self, message: str) -> None:
        self.problem.setText(message)
        self.problem.setVisible(bool(message))

    def _refresh(self) -> None:
        if self._busy or self._refreshing:
            return
        self._refreshing = True
        try:
            self._quality_items()
            self._render()
        finally:
            self._refreshing = False

    def _render(self) -> None:
        self.advanced.sync_container(self.mode.value(), self.captions.value())
        opts = self.options()
        video = opts.mode in ("combined", "video")
        self.captions.setEnabled(video)
        self.quality.setEnabled(opts.mode != "subtitle" and not opts.allow_format)
        self.language.setEnabled(opts.captions != "off")
        self.sidecar.setVisible(opts.captions in ("windows", "original"))
        self.sidecar.setText(
            "Also save separate SRT subtitles"
            if opts.captions == "windows"
            else "Also save separate source subtitles"
        )
        if opts.mode == "subtitle":
            hint = "Save subtitles as a separate SRT. No video will be downloaded."
        elif opts.mode == "audio":
            hint = "Save the sound only. The file format follows the selected audio track."
        else:
            hint = _HELP[opts.captions]
        self.hint.setText(hint)
        self._review = None
        issue = ""
        try:
            self._review = review_arguments(
                opts.extra,
                container=opts.output_format,
                rate=opts.rate,
                captured=bool(self.capture),
                mode=opts.mode,
                allow_format=opts.allow_format,
            )
            issue = self._review.conflict
        except ValueError as exc:
            issue = str(exc)
        self.advanced.refresh(
            opts.mode,
            opts.captions,
            bool(self.info),
            self._review,
            issue,
            "" if self.cfg.review_imported_args else self.cfg.extra_args,
        )
        tags = []
        if opts.clip:
            tags.append("Clip")
        if opts.rate or self._review and self._review.rate:
            rate = self._review.rate if self._review and self._review.rate else opts.rate
            tags.append(rate + "/s")
        if opts.extra:
            tags.append("Custom arguments" if not issue else "Check arguments")
        if opts.thumbnail:
            tags.append("Thumbnail")
        self.advanced_hint.setText(" · ".join(tags) or "Format, clips & custom arguments")
        predict = preview(opts, self.cfg, self.info, self.batch)
        self.output_name.setText(predict.filename)
        self.detail.setText(predict.detail or "Automatic format")
        self.sub_name.setText(predict.sidecar)
        self.sub_row.setVisible(bool(predict.sidecar))
        self.note.setText(predict.note)
        self.note.setVisible(bool(predict.note))
        error = ""
        if issue:
            error = (
                "Resolve the custom arguments on the left."
                if self.toggle.isChecked()
                else "Open Advanced to resolve the custom arguments."
            )
        elif not opts.folder:
            error = "Choose a download folder."
        elif self._allowed:
            try:
                plan_download(
                    self.cfg,
                    opts,
                    self.capture.page_url
                    if self.capture
                    else (self.info.url if self.info else "https://preview.invalid/"),
                    self.info,
                    self.capture,
                )
            except ValueError as exc:
                error = str(exc)
        self.show_error(error)
        self.submit.setEnabled(self._allowed and not error)

    def _remove_conflicts(self) -> None:
        if self._review:
            self.advanced.extra.setText(self._review.without_conflicts)

    def _apply_custom(self) -> None:
        review = self._review
        if not review:
            return
        self._busy = True
        if review.container:
            if self.captions.value() == "windows" and review.container != "mkv":
                self.captions.choose("separate")
            self.advanced.set_container(review.container)
        if review.rate:
            self.advanced.set_rate(review.rate)
        self.advanced.allow_format = review.format_override
        self._busy = False
        self._refresh()

    def _save_args(self, text: str) -> None:
        if text:
            if not self._review or self._review.conflict:
                self.show_error("Resolve the custom options before saving them.")
                return
            prompt = "Use these arguments for future downloads, including batches?"
        else:
            prompt = "Remove the saved arguments for future downloads?"
        if QMessageBox.question(self, "Default arguments", prompt) == QMessageBox.StandardButton.Yes:
            self.cfg.extra_args = text
            self.cfg.review_imported_args = False
            self.settings_changed.emit()
            self._refresh()
