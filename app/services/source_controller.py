"""Own one editor's source identity and ignore callbacks from superseded workers."""

from __future__ import annotations

from dataclasses import replace
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Signal, Slot

from app.config import AppConfig
from app.core.command_builder import build_analyze_command
from app.core.validation import redact_text, validate_proxy_url, validate_url
from app.models import CapturedStream, VideoInfo
from app.services.stream_sniffer import NativeFirefoxSniffWorker
from app.services.workers import AnalyzeWorker, ThumbnailLoader


class SourceController(QObject):
    status = Signal(str, str)
    metadata = Signal(object, object)
    thumbnail = Signal(bytes)
    choices = Signal(object)

    def __init__(self, cfg: AppConfig, parent: QObject):
        super().__init__(parent)
        self.cfg = cfg
        self.generation = 0
        self.page = ""
        self.info: VideoInfo | None = None
        self.capture: CapturedStream | None = None
        self._analysis: AnalyzeWorker | None = None
        self._sniff: NativeFirefoxSniffWorker | None = None
        self._image: ThumbnailLoader | None = None

    @property
    def busy(self) -> bool:
        return bool(self._analysis or self._sniff)

    def change(self, page: str) -> None:
        self._invalidate()
        self.page = page.strip()
        self.status.emit("idle", "")

    def cancel(self) -> None:
        self._invalidate()
        self.status.emit("idle", "Stopped. The original page link is still here.")

    def _invalidate(self) -> None:
        self.generation += 1
        for task in (self._analysis, self._sniff, self._image):
            if task:
                task.cancel()
        self._analysis = self._sniff = self._image = None
        self.capture = None
        self.info = None

    def _preflight(self) -> None:
        validate_url(self.page)
        validate_proxy_url(self.cfg.proxy)
        if not self.cfg.resolved_ytdlp():
            raise ValueError("Select or install yt-dlp in Settings → Tools.")

    def analyze(self) -> None:
        self._invalidate()
        self._analyze()

    def _analyze(self) -> None:
        cfg = self.cfg
        captured = self.capture
        try:
            self._preflight()
            if (
                not captured
                and cfg.cookie_mode == "file"
                and not cfg.cookie_file
                and not cfg.mimic_firefox
            ):
                raise ValueError("Select a cookies file in Settings → Network.")
            url = captured.stream_url if captured else self.page
            cmd = build_analyze_command(
                cfg.resolved_ytdlp(),
                url,
                cookie_mode="none" if captured else cfg.cookie_mode,
                cookie_browser=cfg.cookie_browser,
                cookie_browser_profile="" if captured else cfg.cookie_browser_profile,
                cookie_file="" if captured else cfg.cookie_file,
                proxy=cfg.proxy,
                force_ipv4=cfg.force_ipv4,
                mimic_firefox=cfg.mimic_firefox and not captured,
                custom_referer=captured.referer if captured else "",
            )
        except ValueError as exc:
            self._failure(str(exc))
            return
        self._analysis = task = AnalyzeWorker(
            cmd, url, self, generation=self.generation, captured=bool(captured)
        )
        task.finished.connect(self._analyzed)
        task.finished.connect(task.deleteLater)
        self.status.emit(
            "analyzing",
            "Checking the Firefox stream…" if captured else "Looking up video, audio and subtitles…",
        )
        task.start()

    @Slot()
    def _analyzed(self) -> None:
        task = self.sender()
        if (
            not isinstance(task, AnalyzeWorker)
            or task is not self._analysis
            or task.generation != self.generation
        ):
            return
        self._analysis = None
        info = task.info
        if not info:
            self._failure(task.error or "No stream details found.")
            return
        if self.capture:
            if self._sniff:
                self._sniff.accept(self.cfg.close_capture_tab)
                self._sniff = None
            title = self.capture.page_title or urlsplit(self.page).hostname or "Firefox video"
            info = replace(info, title=title, description="", uploader="", raw_json={})
        self.info = info
        self.metadata.emit(info, self.capture)
        self.status.emit("ready", "")
        if info.thumbnail_url and not self.capture:
            self._image = image = ThumbnailLoader(self.generation, info.thumbnail_url, self)
            image.loaded.connect(self._loaded)
            image.finished.connect(self._image_done)
            image.finished.connect(image.deleteLater)
            image.start()

    @Slot(int, bytes)
    def _loaded(self, seq: int, data: bytes) -> None:
        if seq == self.generation and self.info is not None:
            self.thumbnail.emit(data)

    @Slot()
    def _image_done(self) -> None:
        if self._image is self.sender():
            self._image = None

    def sniff(self) -> None:
        self._invalidate()
        try:
            self._preflight()
        except ValueError as exc:
            self._failure(str(exc))
            return
        self._sniff = task = NativeFirefoxSniffWorker(self.page, parent=self)
        task.status_changed.connect(self._capture_status)
        task.failed.connect(self._capture_failed)
        task.stream_captured.connect(self._captured)
        task.candidates.connect(self._candidates)
        task.finished.connect(self._sniff_done)
        task.finished.connect(task.deleteLater)
        self.status.emit("sniffing", "Connecting to Firefox…")
        task.start()

    @Slot()
    def _sniff_done(self) -> None:
        if self._sniff is self.sender():
            self._sniff = None

    @Slot(str)
    def _capture_status(self, text: str) -> None:
        if self.sender() is self._sniff:
            self.status.emit("sniffing", text)

    @Slot(object)
    def _captured(self, stream: CapturedStream) -> None:
        if self.sender() is self._sniff:
            self.capture = stream
            self._analyze()

    @Slot(object)
    def _candidates(self, items: object) -> None:
        if self.sender() is self._sniff:
            self.choices.emit(items)

    def choose(self, number: int) -> None:
        if self._sniff:
            self._sniff.session.choose(number)
            self.status.emit("sniffing", "Retrieving the selected stream…")

    def extend(self) -> None:
        if self._sniff:
            self._sniff.session.extend()

    @Slot(str)
    def _capture_failed(self, text: str) -> None:
        if self.sender() is self._sniff:
            self._failure(text, firefox=True)

    def _failure(self, text: str, firefox: bool = False) -> None:
        was_capture = bool(firefox or self.capture or self._sniff)
        self._invalidate()
        self.status.emit("capture_error" if was_capture else "error", redact_text(text))
