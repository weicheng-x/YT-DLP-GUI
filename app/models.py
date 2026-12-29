"""Domain models and display formatters for YT-DLP-GUI."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.constants import (
    DEFAULT_CONCURRENT_FRAGMENTS,
    DEFAULT_FILENAME_TEMPLATE,
    DEFAULT_SUBTITLE_LANGS,
)

CODEC_PREFIX_MAP: tuple[tuple[tuple[str, ...], str], ...] = (
    (("avc1", "h264"), "H.264"),
    (("hev1", "hvc1", "hevc", "h265"), "HEVC"),
    (("vp09", "vp9"), "VP9"),
    (("vp8",), "VP8"),
    (("av01", "av1"), "AV1"),
    (("mp4a",), "AAC"),
    (("opus",), "Opus"),
    (("ec-3", "ec3"), "EAC3"),
    (("ac-3", "ac3"), "AC3"),
    (("flac",), "FLAC"),
    (("vorbis",), "Vorbis"),
    (("mp3",), "MP3"),
)

CHANNEL_NAMES: dict[int, str] = {1: "mono", 2: "stereo", 6: "5.1", 8: "7.1"}


def format_bytes(num_bytes: float | None) -> str:
    """Format a byte count into a human-readable string."""
    if num_bytes is None or num_bytes < 0:
        return "0.00 MB"
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(num_bytes)
    idx = 0
    while value >= 1024.0 and idx < len(units) - 1:
        value /= 1024.0
        idx += 1
    return f"{value:.2f} {units[idx]}"


def format_duration(seconds: float | None) -> str:
    """Format seconds into MM:SS or H:MM:SS."""
    if seconds is None or seconds < 0:
        return ""
    total = round(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def clean_codec(codec: str | None) -> str:
    """Normalize raw codec strings into concise human-readable labels."""
    if not codec or codec == "none":
        return ""
    lowered = codec.lower()
    for prefixes, label in CODEC_PREFIX_MAP:
        if any(lowered.startswith(prefix) for prefix in prefixes):
            return label
    return codec.split(".")[0].upper()


@dataclass
class VideoFormat:
    """Represents a selectable video format stream."""

    format_id: str
    ext: str = ""
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    vcodec: str = ""
    acodec: str = ""
    dynamic_range: str = "SDR"
    vbr: float | None = None
    tbr: float | None = None
    filesize: int | None = None
    format_note: str = ""
    has_audio: bool = False

    @property
    def resolution(self) -> str:
        if self.width and self.height:
            return f"{self.width}x{self.height}"
        if self.height:
            return f"{self.height}p"
        return self.format_note or "Unknown"

    def display_label(self) -> str:
        res = self.resolution.ljust(10)
        dr = (self.dynamic_range or "SDR").ljust(5)
        fps_str = f"{self.fps:g}" if self.fps else ""
        fps_col = fps_str.ljust(6)
        ext_col = (self.ext or "").ljust(5)
        codec = clean_codec(self.vcodec) or "Unknown"
        codec_col = codec.ljust(7)
        extras: list[str] = []
        if self.vbr:
            extras.append(f"{self.vbr:.0f}k")
        elif self.tbr:
            extras.append(f"{self.tbr:.0f}k")
        if self.filesize:
            extras.append(format_bytes(self.filesize))
        if self.has_audio:
            extras.append("+audio")
        extra_str = f"  ({' · '.join(extras)})" if extras else ""
        return f"{res} {dr} {fps_col} {ext_col} {codec_col}{extra_str}".rstrip()


@dataclass
class AudioFormat:
    """Represents a selectable audio format stream."""

    format_id: str
    ext: str = ""
    acodec: str = ""
    abr: float | None = None
    tbr: float | None = None
    asr: int | None = None
    audio_channels: int | None = None
    language: str = ""
    filesize: int | None = None
    format_note: str = ""

    def display_label(self) -> str:
        bitrate = self.abr or self.tbr
        if bitrate:
            br_str = f"{bitrate:.0f}k"
        elif self.format_note:
            note = self.format_note.strip()
            if len(note) > 16 and "," in note:
                note = note.split(",")[-1].strip()
            br_str = note[:16] if note else "Unknown"
        else:
            br_str = "Unknown"
        br_col = br_str.ljust(10)
        codec = clean_codec(self.acodec)
        codec_col = (codec or "").ljust(7)
        ext_col = (self.ext or "").ljust(5)
        extras: list[str] = []
        if self.asr:
            extras.append(f"{self.asr / 1000:g}kHz")
        if self.audio_channels:
            extras.append(CHANNEL_NAMES.get(self.audio_channels, f"{self.audio_channels}ch"))
        if self.language and self.language.lower() != "und":
            extras.append(self.language)
        if self.filesize:
            extras.append(format_bytes(self.filesize))
        extra_str = f"  ({' · '.join(extras)})" if extras else ""
        return f"{br_col} {ext_col} {codec_col}{extra_str}".rstrip()


@dataclass(frozen=True)
class SubtitleFormat:
    """Represents a selectable subtitle track."""

    lang: str
    name: str = ""
    ext: str = ""
    is_auto: bool = False

    def display_label(self) -> str:
        kind = " [Auto]" if self.is_auto else ""
        label = f"{self.lang}"
        if self.name and self.name.lower() != self.lang.lower():
            label += f" - {self.name}"
        if self.ext:
            label += f" ({self.ext})"
        return f"{label}{kind}"


@dataclass
class VideoInfo:
    """Parsed video metadata and available streams."""

    url: str
    title: str = ""
    description: str = ""
    duration: float | None = None
    thumbnail_url: str = ""
    uploader: str = ""
    extractor: str = ""
    video_formats: list[VideoFormat] = field(default_factory=list)
    audio_formats: list[AudioFormat] = field(default_factory=list)
    subtitles: list[SubtitleFormat] = field(default_factory=list)
    raw_json: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DownloadRequest:
    """Immutable plan shared by the preview, queue and runner."""

    url: str
    output_path: str
    mode: str = "combined"  # combined, video (silent), audio, subtitle, copy
    target_kind: str = ""  # folder or file. Empty only for older API callers.
    caption_mode: str = ""  # windows, original, external, separate, burn, off
    include_auto: bool = False
    collision: str = "keep"
    source_page: str = ""
    copy_stream: int | None = None
    copy_sidecar: str = ""
    copy_language: str = ""
    separate_inputs: bool = False
    custom_format: bool = False
    captured: bool = False
    video_format_id: str | None = None
    audio_format_id: str | None = None
    subtitle: SubtitleFormat | None = None
    download_thumbnail: bool = False
    cookie_mode: str = "none"  # "none", "browser", "file"
    cookie_browser: str = "chrome"
    cookie_browser_profile: str = ""
    cookie_file: str = ""
    mimic_firefox: bool = False
    custom_referer: str = ""
    proxy: str = ""
    force_ipv4: bool = False
    rate_limit: str = ""
    use_aria2c: bool = False
    aria2c_connections: int = 16
    concurrent_fragments: int = DEFAULT_CONCURRENT_FRAGMENTS
    temp_dir: str = ""
    container_format: str = "mkv"
    embed_subtitles: bool = True
    keep_external_subtitles: bool = False
    preferred_sub_langs: str = DEFAULT_SUBTITLE_LANGS
    auto_sub_fallback: bool = False
    quality_preset: str = "best"
    audio_quality_preset: str = "best"
    title_hint: str = ""
    filename_template: str = DEFAULT_FILENAME_TEMPLATE
    fast_postprocess: bool = False
    embed_thumbnail: bool = False
    embed_metadata: bool = False
    embed_chapters: bool = False
    split_chapters: bool = False
    force_overwrite: bool = False
    sponsorblock_remove: bool = False
    clip_enabled: bool = False
    clip_start: str = ""
    clip_end: str = ""
    force_keyframes: bool = False
    extra_args: str = ""
    arguments: tuple[str, ...] | None = None

    @property
    def is_folder(self) -> bool:
        if self.target_kind:
            return self.target_kind == "folder"
        from pathlib import Path

        path = Path(self.output_path)
        return path.is_dir() or not path.suffix

    @property
    def captions(self) -> str:
        if self.caption_mode:
            return self.caption_mode
        if self.mode == "subtitle":
            return "external"
        if not (self.subtitle or self.auto_sub_fallback) or self.mode == "audio":
            return "off"
        return "original" if self.embed_subtitles else "external"

    @property
    def target_mode(self) -> str:
        if self.mode != "combined":
            return self.mode
        if self.quality_preset == "audio":
            return "audio"
        return "video" if self.audio_quality_preset == "none" else "combined"

    @property
    def native_caption_pipeline(self) -> bool:
        # yt-dlp drops an explicitly selected automatic track after embedding it.
        # Let yt-dlp cut the separate file, then embed that same file with FFmpeg.
        if self.keep_external_subtitles and self.subtitle and self.subtitle.is_auto:
            return False
        # Otherwise embed before optional processing so cuts and chapter
        # splits apply to the embedded tracks too.
        return (
            self.target_mode == "combined"
            and self.captions in ("windows", "original")
            and not self.fast_postprocess
            and not self.clip_enabled
            and (
                self.split_chapters
                or self.sponsorblock_remove
                or self.embed_thumbnail
                or self.embed_metadata
            )
        )

    @property
    def custom_mux(self) -> bool:
        if self.native_caption_pipeline:
            return False
        return self.target_mode in ("copy", "video") or (
            self.target_mode == "combined"
            and (
                self.captions in ("windows", "burn")
                or (self.captions == "original" and bool(self.subtitle and self.subtitle.is_auto))
            )
        )


class JobState(str, Enum):
    QUEUED = "Queued"
    RUNNING = "Running"
    CANCELLING = "Cancelling"
    DONE = "Done"
    WARNING = "Saved with warnings"
    SKIPPED = "Skipped"
    FAILED = "Error"
    CANCELLED = "Cancelled"

    @property
    def terminal(self) -> bool:
        return self not in (self.QUEUED, self.RUNNING, self.CANCELLING)


@dataclass(frozen=True)
class JobResult:
    state: JobState
    message: str
    files: tuple[str, ...] = ()
    recovery_dir: str = ""


@dataclass
class ProgressInfo:
    """Live download progress snapshot."""

    downloader: str = "Native"
    downloaded_bytes: float = 0.0
    total_bytes: float = 0.0
    speed_bytes: float = 0.0
    percent: float = 0.0
    status: str = "Idle"
    fragment_index: int = 0
    fragment_count: int = 0
    stream_stage: str = ""


@dataclass
class DownloadJob:
    """Tracks a queued, active, or completed download job."""

    job_id: str
    request: DownloadRequest
    title: str
    format_summary: str
    status: JobState = JobState.QUEUED
    attempt: int = 0
    progress: ProgressInfo = field(default_factory=ProgressInfo)
    elapsed_secs: int = 0
    error_message: str = ""
    final_output_path: str = ""
    artifacts: tuple[str, ...] = ()
    recovery_dir: str = ""


@dataclass(frozen=True)
class CapturedStream:
    """Selected media from the paired Firefox tab, without browser credentials."""

    stream_url: str
    page_url: str
    page_title: str = ""
    referer: str = ""
    content_type: str = ""


@dataclass
class FirefoxEnvStatus:
    """Diagnostic status for Firefox cookies + curl_cffi TLS impersonation."""

    impersonate_ready: bool
    curl_cffi_installed: bool
    firefox_profile_found: bool
    firefox_db_locked: bool
    detail: str

    @property
    def has_warning(self) -> bool:
        return not self.impersonate_ready or self.firefox_db_locked or not self.firefox_profile_found
