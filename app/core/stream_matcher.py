"""Pure stream URL and MIME-type matching helpers for browser network sniffing."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from app.constants import (
    IGNORED_SEGMENT_EXTS,
    MIN_MP4_SNIFF_BYTES,
    STREAM_CONTENT_TYPES,
    STREAM_URL_KEYWORDS,
)
from app.models import CapturedStream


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
    ct_matched = any(ct in ct_lower for ct in STREAM_CONTENT_TYPES)
    if not (url_matched or ct_matched):
        return False

    is_mp4 = "video/mp4" in ct_lower or path_lower.endswith(".mp4")
    return not (
        is_mp4 and content_length is not None and 0 <= content_length < MIN_MP4_SNIFF_BYTES
    )


def format_cookie_header(cookies: list[dict[str, object]]) -> str:
    """Format Playwright cookie dicts into an HTTP Cookie header string."""
    pairs: list[str] = []
    for cookie in cookies:
        name = str(cookie.get("name") or "").strip()
        value = str(cookie.get("value") or "")
        if name:
            pairs.append(f"{name}={value}")
    return "; ".join(pairs)


def parse_captured_stream_payload(
    data: dict[str, Any],
    fallback_page_url: str = "",
) -> CapturedStream | None:
    """Validate a JSON payload from the companion extension into a CapturedStream."""
    if not isinstance(data, dict):
        return None
    stream_url = str(data.get("stream_url") or "").strip()
    if not stream_url:
        return None
    content_type = str(data.get("content_type") or "").strip()
    raw_len = data.get("content_length")
    content_length: int | None = None
    if isinstance(raw_len, int) and not isinstance(raw_len, bool):
        content_length = raw_len
    elif isinstance(raw_len, str) and raw_len.strip().isdigit():
        content_length = int(raw_len.strip())

    if not is_stream_response(stream_url, content_type, content_length):
        return None

    page_url = str(data.get("page_url") or "").strip() or fallback_page_url
    referer = str(data.get("referer") or "").strip() or page_url
    return CapturedStream(
        stream_url=stream_url,
        page_url=page_url,
        page_title=str(data.get("page_title") or "").strip(),
        user_agent=str(data.get("user_agent") or "").strip(),
        referer=referer,
        cookie=str(data.get("cookie") or "").strip(),
        content_type=content_type,
    )
