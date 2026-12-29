"""Pure parsers for yt-dlp progress templates, aria2c output, and post-processing lines."""

from __future__ import annotations

import re

from app.models import ProgressInfo

ARIA2_RE = re.compile(
    r"([0-9.]+)\s*(B|KiB|MiB|GiB|KB|MB|GB)\s*/\s*([0-9.]+)\s*(B|KiB|MiB|GiB|KB|MB|GB)"
    r"(?:\((\d+)%\))?",
    re.IGNORECASE,
)
ARIA2_SPEED_RE = re.compile(r"\bDL:([0-9.]+)\s*(B|KiB|MiB|GiB|KB|MB|GB)", re.IGNORECASE)

UNIT_MULTIPLIERS: dict[str, int] = {
    "b": 1,
    "kb": 1000,
    "kib": 1024,
    "mb": 1000**2,
    "mib": 1024**2,
    "gb": 1000**3,
    "gib": 1024**3,
}

_MOVEFILES_DEST_RE = re.compile(r'\[MoveFiles\]\s+Moving file\s+".+?"\s+to\s+"(.+)"')
_MERGER_DEST_RE = re.compile(r'\[Merger\]\s+Merging formats into\s+"(.+)"')
_DOWNLOAD_DEST_RE = re.compile(r"\[download\]\s+Destination:\s+(.+)")

_SUBTITLE_EXTS: frozenset[str] = frozenset(
    {".vtt", ".srt", ".ass", ".ttml", ".lrc", ".srv1", ".srv2", ".srv3"}
)
_AUDIO_EXTS: frozenset[str] = frozenset(
    {".m4a", ".mp3", ".opus", ".ogg", ".flac", ".aac", ".wav", ".weba"}
)


def detect_stream_stage(dest_path: str, completed_streams: int = 0) -> str:
    """Infer a concise stream stage label (Video/Audio/Subtitles) from a destination path."""
    cleaned = (dest_path or "").strip().lower()
    if any(cleaned.endswith(ext) for ext in _SUBTITLE_EXTS):
        return "Subtitles"
    if (
        any(cleaned.endswith(ext) for ext in _AUDIO_EXTS)
        or ".faudio" in cleaned.replace("\\", "/").rsplit("/", 1)[-1]
    ):
        return "Audio"
    if completed_streams == 0:
        return "Video"
    return f"Stream {completed_streams + 1}"


def _to_float(val: str) -> float | None:
    cleaned = val.strip()
    if not cleaned or cleaned in ("NA", "None", "none", "N/A"):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _to_int(val: str) -> int:
    num = _to_float(val)
    return int(num) if num is not None and num >= 0 else 0


def _parse_size(num: str, unit: str) -> float:
    return float(num) * UNIT_MULTIPLIERS.get(unit.lower(), 1)


def apply_progress_payload(payload: str, progress: ProgressInfo) -> None:
    """Update ProgressInfo in place from a structured __PROGRESS__| line."""
    parts = payload.split("|")
    if len(parts) < 6:
        return

    downloaded = _to_float(parts[0])
    total = _to_float(parts[1]) or _to_float(parts[2])
    speed = _to_float(parts[3])
    percent_str = parts[4].replace("%", "").strip()
    status = parts[5].strip()
    frag_idx = _to_int(parts[6]) if len(parts) > 6 else 0
    frag_cnt = _to_int(parts[7]) if len(parts) > 7 else 0

    if downloaded is not None:
        progress.downloaded_bytes = downloaded
    progress.total_bytes = total or 0
    progress.speed_bytes = speed or 0
    progress.fragment_index = frag_idx
    progress.fragment_count = frag_cnt

    pct = _to_float(percent_str)
    if pct is not None:
        progress.percent = max(0.0, min(100.0, pct))
    elif progress.total_bytes > 0:
        progress.percent = min(100.0, progress.downloaded_bytes / progress.total_bytes * 100.0)
    elif frag_cnt > 0 and frag_idx > 0:
        progress.percent = max(0.0, min(100.0, frag_idx / frag_cnt * 100.0))
    else:
        progress.percent = 0.0

    if status == "finished":
        progress.status = "Finalizing..."
        progress.percent = 100.0
    elif status == "downloading":
        prefix = f"Downloading {progress.stream_stage}" if progress.stream_stage else "Downloading"
        if frag_cnt > 0 and frag_idx > 0 and progress.total_bytes <= 0:
            progress.status = f"{prefix} (frag {frag_idx}/{frag_cnt}, {progress.percent:.1f}%)"
        else:
            progress.status = f"{prefix} ({progress.percent:.1f}%)"


def apply_aria2_line(line: str, progress: ProgressInfo) -> bool:
    """Update ProgressInfo from aria2c console summary line; return True if matched."""
    match = ARIA2_RE.search(line)
    if not match:
        return False
    progress.downloaded_bytes = _parse_size(match.group(1), match.group(2))
    progress.total_bytes = _parse_size(match.group(3), match.group(4))
    if match.group(5):
        progress.percent = float(match.group(5))
    elif progress.total_bytes > 0:
        progress.percent = min(100.0, progress.downloaded_bytes / progress.total_bytes * 100.0)
    speed = ARIA2_SPEED_RE.search(line)
    progress.speed_bytes = _parse_size(speed.group(1), speed.group(2)) if speed else 0
    progress.status = f"Downloading ({progress.percent:.1f}%)"
    return True


def detect_postprocess_status(line: str) -> str | None:
    """Map yt-dlp stage log tags to concise user-facing status labels."""
    if "[EmbedSubtitle]" in line:
        return "Embedding subtitles..."
    if "[Merger]" in line:
        return "Merging..."
    if "[SponsorBlock] Fetching" in line:
        return "Fetching SponsorBlock..."
    if "[ModifyChapters] Removing chapters" in line:
        return "Cutting sponsors..."
    if "[SplitChapters]" in line:
        return "Splitting chapters..."
    if "[VideoRemuxer]" in line:
        return "Remuxing..."
    if "[VideoConvertor]" in line:
        return "Converting..."
    if "[ThumbnailsConvertor]" in line or "[EmbedThumbnail]" in line:
        return "Embedding thumbnail..."
    if "[Metadata]" in line:
        return "Embedding metadata..."
    if "[MoveFiles]" in line:
        return "Moving to folder..."
    if "[ExtractAudio]" in line or "[Fixup" in line:
        return "Processing..."
    return None


def detect_destination_path(line: str) -> str | None:
    """Extract output file path from yt-dlp MoveFiles, Merger, or Download destination lines."""
    moved = _MOVEFILES_DEST_RE.search(line)
    if moved:
        return moved.group(1).strip()
    merger = _MERGER_DEST_RE.search(line)
    if merger:
        return merger.group(1).strip()
    dest = _DOWNLOAD_DEST_RE.search(line)
    if dest:
        return dest.group(1).strip()
    return None
