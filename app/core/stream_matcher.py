"""Pure stream URL and MIME-type matching helpers for browser network sniffing."""

from __future__ import annotations

from urllib.parse import urlparse

from app.constants import (
    IGNORED_SEGMENT_EXTS,
    MIN_MP4_SNIFF_BYTES,
    STREAM_CONTENT_TYPES,
    STREAM_URL_KEYWORDS,
)


def is_stream_url(url: str) -> bool:
    """Return True if an HTTP(S) URL points to a manifest (.m3u8/.mpd) or .mp4 stream."""
    cleaned = (url or "").strip()
    if not cleaned:
        return False
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return False

    path_lower = parsed.path.lower()
    if any(path_lower.endswith(ext) for ext in IGNORED_SEGMENT_EXTS):
        return False
    if any(kw in path_lower for kw in STREAM_URL_KEYWORDS):
        return True

    query_lower = parsed.query.lower()
    return any(kw in query_lower for kw in (".m3u8", ".mpd"))


def is_stream_response(
    url: str,
    content_type: str,
    content_length: int | None = None,
) -> bool:
    """Return True if a network response represents a capturable media stream."""
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return False

    path_lower = parsed.path.lower()
    if any(path_lower.endswith(ext) for ext in IGNORED_SEGMENT_EXTS):
        return False

    ct_lower = (content_type or "").split(";", 1)[0].strip().lower()
    url_matched = is_stream_url(cleaned)
    if ct_lower in ("text/html", "application/json", "application/xhtml+xml"):
        return False
    ct_matched = ct_lower in STREAM_CONTENT_TYPES
    if not (url_matched or ct_matched):
        return False

    is_mp4 = "video/mp4" in ct_lower or path_lower.endswith(".mp4")
    return not (is_mp4 and content_length is not None and 0 <= content_length < MIN_MP4_SNIFF_BYTES)
