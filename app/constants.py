"""Centralized constants and defaults for YT-DLP-GUI."""

from __future__ import annotations

import os

APP_NAME = "yt-dlp-gui"
DEFAULT_FILENAME_TEMPLATE = "%(title)s"
DEFAULT_CONTAINER = "mkv"

CONTAINERS: tuple[str, ...] = ("mkv", "mp4", "webm", "auto")
BROWSERS: tuple[str, ...] = (
    "chrome",
    "edge",
    "firefox",
    "brave",
    "opera",
    "vivaldi",
    "chromium",
    "safari",
)
QUALITY_PRESETS: tuple[tuple[str, str], ...] = (
    ("Best Available", "best"),
    ("1080p", "1080"),
    ("720p", "720"),
    ("480p", "480"),
    ("Audio Only", "audio"),
)
AUDIO_QUALITY_PRESETS: tuple[tuple[str, str], ...] = (
    ("Best", "best"),
    ("Medium (<=128k)", "medium"),
    ("None (Video Only)", "none"),
)

DEFAULT_CONCURRENT_DOWNLOADS = 3
MIN_CONCURRENT_DOWNLOADS = 1
MAX_CONCURRENT_DOWNLOADS = 6

DEFAULT_CONCURRENT_FRAGMENTS = 8
MAX_CONCURRENT_FRAGMENTS = 32
MAX_ARIA2_CONNECTIONS = 16
MAX_LOG_LINES = 2000
MAX_FILENAME_LEN = 160
DEFAULT_SUBTITLE_LANGS = "all,-live_chat"
LEGACY_DEFAULT_SUBTITLE_LANGS = "en.*,en"
CONFIG_SCHEMA_VERSION = 2
PROGRESS_EMIT_INTERVAL_SECS = 0.1
LOG_FLUSH_INTERVAL_MS = 100

PROGRESS_PREFIX = "__PROGRESS__|"
PROGRESS_TEMPLATE = (
    f"download:{PROGRESS_PREFIX}"
    "%(progress.downloaded_bytes)s|"
    "%(progress.total_bytes)s|"
    "%(progress.total_bytes_estimate)s|"
    "%(progress.speed)s|"
    "%(progress._percent_str)s|"
    "%(progress.status)s|"
    "%(progress.fragment_index)s|"
    "%(progress.fragment_count)s"
)

YTDLP_RELEASE_URL = (
    "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"
    if os.name == "nt"
    else "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
)
HTTP_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

SUBPROCESS_TIMEOUT_SECS = 5
DOWNLOAD_URL_TIMEOUT_SECS = 60
THUMBNAIL_TIMEOUT_SECS = 10

STREAM_URL_KEYWORDS: tuple[str, ...] = (".m3u8", ".mpd", ".mp4")
STREAM_CONTENT_TYPES: tuple[str, ...] = (
    "application/vnd.apple.mpegurl",
    "application/x-mpegurl",
    "application/dash+xml",
    "video/mp4",
)
IGNORED_SEGMENT_EXTS: tuple[str, ...] = (".ts", ".m4s", ".vtt", ".srt", ".key")
MIN_MP4_SNIFF_BYTES = 50_000
SNIFF_BRIDGE_HOST = "127.0.0.1"
SNIFF_BRIDGE_PORT = 47892
SNIFF_TIMEOUT_SECS = 60
SNIFF_MAX_PAYLOAD_BYTES = 65_536
FIREFOX_IMPERSONATE_TARGET = "firefox"

WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
