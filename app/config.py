"""Application configuration persistence and executable discovery."""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from app.constants import (
    APP_NAME,
    CONFIG_SCHEMA_VERSION,
    DEFAULT_CONCURRENT_DOWNLOADS,
    DEFAULT_CONCURRENT_FRAGMENTS,
    DEFAULT_CONTAINER,
    DEFAULT_FILENAME_TEMPLATE,
    DEFAULT_SUBTITLE_LANGS,
    LEGACY_DEFAULT_SUBTITLE_LANGS,
)
from app.core.validation import sanitize_filename

__all__ = [
    "AppConfig",
    "app_base_dir",
    "default_downloads_dir",
    "default_temp_dir",
    "find_executable",
    "managed_bin_dir",
    "sanitize_filename",
]

logger = logging.getLogger(__name__)


def app_base_dir() -> Path:
    """Return the application directory (adjacent to exe when frozen)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def managed_bin_dir() -> Path:
    """Return the per-user managed binary directory for self-updated yt-dlp."""
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return root / APP_NAME / "bin"
    return Path.home() / ".local" / "share" / APP_NAME / "bin"


def default_downloads_dir() -> str:
    """Return the current user's Downloads folder (or home folder fallback)."""
    downloads = Path.home() / "Downloads"
    if downloads.exists():
        return str(downloads)
    return str(Path.home())


def default_temp_dir() -> str:
    """Return the OS temporary staging directory for fast download/post-processing I/O."""
    return str(Path(tempfile.gettempdir()) / APP_NAME)


def find_executable(name: str, configured_path: str = "") -> str:
    """Resolve an executable path: configured -> app folder -> managed bin -> PATH."""
    if configured_path:
        p = Path(configured_path)
        if p.is_file():
            return str(p)
        found_cfg = shutil.which(configured_path)
        if found_cfg:
            return found_cfg

    candidates = [name]
    if os.name == "nt" and not name.lower().endswith(".exe"):
        candidates.insert(0, f"{name}.exe")

    base = app_base_dir()
    search_dirs = [base, base / "bin", base / "tools", managed_bin_dir()]
    for directory in search_dirs:
        for cand in candidates:
            candidate_path = directory / cand
            if candidate_path.is_file():
                return str(candidate_path)

    for cand in candidates:
        found = shutil.which(cand)
        if found:
            return found

    return ""


@dataclass
class AppConfig:
    """Persisted user configuration stored in config.json."""

    ytdlp_path: str = ""
    ffmpeg_path: str = ""
    aria2c_path: str = ""

    # Blank means dynamically resolve user's system Downloads at runtime (no PII baked in)
    default_output_dir: str = ""
    use_temp_dir: bool = True
    temp_dir: str = ""
    filename_template: str = DEFAULT_FILENAME_TEMPLATE
    default_container: str = DEFAULT_CONTAINER

    monitor_clipboard: bool = False
    auto_analyze_clipboard: bool = False
    always_on_top: bool = False

    cookie_mode: str = "none"
    cookie_browser: str = "chrome"
    cookie_browser_profile: str = ""
    cookie_file: str = ""
    mimic_firefox: bool = False
    proxy: str = ""
    force_ipv4: bool = False
    rate_limit: str = ""
    use_aria2c: bool = False
    aria2c_connections: int = 16
    concurrent_fragments: int = DEFAULT_CONCURRENT_FRAGMENTS
    max_concurrent_downloads: int = DEFAULT_CONCURRENT_DOWNLOADS
    embed_subtitles: bool = True
    keep_external_subtitles: bool = False
    preferred_sub_langs: str = DEFAULT_SUBTITLE_LANGS
    fast_postprocess: bool = False
    embed_thumbnail: bool = False
    embed_metadata: bool = False
    embed_chapters: bool = False
    split_chapters: bool = False
    force_overwrite: bool = True
    sponsorblock_remove: bool = False
    extra_args: str = ""

    window_width: int = 860
    window_height: int = 560
    config_version: int = CONFIG_SCHEMA_VERSION

    @classmethod
    def config_file_path(cls) -> Path:
        return app_base_dir() / "config.json"

    @classmethod
    def load(cls) -> AppConfig:
        path = cls.config_file_path()
        if not path.is_file():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return cls()
            valid_keys = set(cls.__dataclass_fields__.keys())
            filtered = {k: v for k, v in data.items() if k in valid_keys}
            raw_version = data.get("config_version", 1)
            if not isinstance(raw_version, int) or raw_version < CONFIG_SCHEMA_VERSION:
                if filtered.get("preferred_sub_langs") == LEGACY_DEFAULT_SUBTITLE_LANGS:
                    filtered["preferred_sub_langs"] = DEFAULT_SUBTITLE_LANGS
                filtered["config_version"] = CONFIG_SCHEMA_VERSION
            return cls(**filtered)
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            logger.warning("Failed to load config from %s: %s", path, exc)
            return cls()

    def save(self) -> None:
        path = self.config_file_path()
        try:
            path.write_text(
                json.dumps(asdict(self), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("Failed to save config to %s: %s", path, exc)

    def resolved_output_dir(self) -> str:
        """Return configured download directory or dynamic OS Downloads folder."""
        cleaned = self.default_output_dir.strip()
        return cleaned if cleaned else default_downloads_dir()

    def resolved_temp_dir(self) -> str:
        """Return configured temp staging directory or dynamic OS temp folder."""
        cleaned = self.temp_dir.strip()
        return cleaned if cleaned else default_temp_dir()

    def resolved_ytdlp(self) -> str:
        return find_executable("yt-dlp", self.ytdlp_path)

    def resolved_ffmpeg(self) -> str:
        return find_executable("ffmpeg", self.ffmpeg_path)

    def resolved_aria2c(self) -> str:
        return find_executable("aria2c", self.aria2c_path)
