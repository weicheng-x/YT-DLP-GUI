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

from app import __version__
from app.constants import (
    ALL_SUBTITLE_LANGS,
    APP_NAME,
    BROWSERS,
    CONFIG_SCHEMA_VERSION,
    CONTAINERS,
    DEFAULT_CONCURRENT_DOWNLOADS,
    DEFAULT_CONCURRENT_FRAGMENTS,
    DEFAULT_CONTAINER,
    DEFAULT_FILENAME_TEMPLATE,
    DEFAULT_SUBTITLE_LANGS,
    LEGACY_DEFAULT_SUBTITLE_LANGS,
    MAX_ARIA2_CONNECTIONS,
    MAX_CONCURRENT_DOWNLOADS,
    MAX_CONCURRENT_FRAGMENTS,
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
            return str(p.resolve())
        found_cfg = shutil.which(configured_path)
        return str(Path(found_cfg).resolve()) if found_cfg else ""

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
            return str(Path(found).resolve())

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
    default_quality: str = "best"
    caption_mode: str = "windows"
    include_auto: bool = False
    collision: str = "keep"
    close_capture_tab: bool = False
    review_imported_args: bool = False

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
    force_overwrite: bool = False  # legacy setting, never inferred from an old install
    sponsorblock_remove: bool = False
    extra_args: str = ""

    window_width: int = 980
    window_height: int = 660
    config_version: int = CONFIG_SCHEMA_VERSION

    @classmethod
    def config_file_path(cls) -> Path:
        override = os.environ.get("YT_DLP_GUI_CONFIG_DIR")
        if override:
            return Path(override) / "config.json"
        if (app_base_dir() / "portable.txt").is_file():
            return app_base_dir() / "config.json"
        base = os.environ.get("APPDATA" if os.name == "nt" else "XDG_CONFIG_HOME")
        return (Path(base) if base else Path.home() / ".config") / APP_NAME / "config.json"

    @classmethod
    def load(cls) -> AppConfig:
        path = cls.config_file_path()
        if not path.is_file() and not os.environ.get("YT_DLP_GUI_CONFIG_DIR"):
            # Read legacy settings once, without rewriting the old installation.
            base = app_base_dir()
            path = base / "config.json"
            if (
                not path.is_file()
                and base.name == "v" + __version__
                and (base.parent / "yt-dlp-gui.exe").is_file()
                and (base.parent / "yt-dlp-gui-firefox-extension.zip").is_file()
            ):
                # Side-by-side builds can reuse an existing installation on first run.
                path = base.parent / "config.json"
        if not path.is_file():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return cls()
            defaults = asdict(cls())
            filtered = {k: v for k, v in data.items() if k in defaults and type(v) is type(defaults[k])}
            version = filtered.get("config_version", 1)
            if version < 2 and filtered.get("preferred_sub_langs") == LEGACY_DEFAULT_SUBTITLE_LANGS:
                filtered["preferred_sub_langs"] = ALL_SUBTITLE_LANGS
            if version < 3:
                filtered["collision"] = "keep"
                if filtered.get("filename_template") == "%(title)s":
                    filtered["filename_template"] = DEFAULT_FILENAME_TEMPLATE
                if not filtered.get("embed_subtitles", True):
                    filtered["caption_mode"] = (
                        "external" if filtered.get("keep_external_subtitles") else "off"
                    )
                elif filtered.get("default_container", "mkv") != "mkv":
                    filtered["caption_mode"] = "original"
                filtered["review_imported_args"] = bool(filtered.get("extra_args"))
            cfg = cls(**filtered)
            cfg.config_version = CONFIG_SCHEMA_VERSION
            cfg.force_overwrite = False
            for name, allowed in (
                ("default_container", CONTAINERS),
                ("cookie_browser", BROWSERS),
                ("cookie_mode", ("none", "browser", "file")),
                ("default_quality", ("best", "1080", "720", "480")),
                ("caption_mode", ("windows", "original", "external", "separate", "burn", "off")),
                ("collision", ("keep", "skip", "ask")),
            ):
                if getattr(cfg, name) not in allowed:
                    setattr(cfg, name, defaults[name])
            for name, lower, upper in (
                ("max_concurrent_downloads", 1, MAX_CONCURRENT_DOWNLOADS),
                ("concurrent_fragments", 1, MAX_CONCURRENT_FRAGMENTS),
                ("aria2c_connections", 1, MAX_ARIA2_CONNECTIONS),
                ("window_width", 780, 4096),
                ("window_height", 500, 2400),
            ):
                setattr(cfg, name, min(upper, max(lower, getattr(cfg, name))))
            return cfg
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            logger.warning("Failed to load config from %s: %s", path, exc)
            return cls()

    def save(self) -> bool:
        path = self.config_file_path()
        temp = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            values = asdict(self)
            from app.core.validation import contains_secrets

            if "@" in self.proxy:
                values["proxy"] = ""
            if contains_secrets(self.extra_args):
                values["extra_args"] = ""
            with tempfile.NamedTemporaryFile(
                mode="w", dir=path.parent, encoding="utf-8", delete=False
            ) as fh:
                temp = Path(fh.name)
                json.dump(values, fh, indent=2, ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temp, path)
            return True
        except OSError as exc:
            logger.warning("Failed to save config to %s: %s", path, exc)
            return False
        finally:
            if temp:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    logger.debug("Could not remove incomplete settings file")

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

    def resolved_ffprobe(self) -> str:
        ffmpeg = self.resolved_ffmpeg()
        if ffmpeg:
            sibling = Path(ffmpeg).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
            if sibling.is_file():
                return str(sibling)
        return find_executable("ffprobe")

    def resolved_aria2c(self) -> str:
        return find_executable("aria2c", self.aria2c_path)
