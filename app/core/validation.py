"""Input validation, filename sanitization, and log redaction helpers."""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from urllib.parse import urlparse

from app.constants import MAX_FILENAME_LEN, WINDOWS_RESERVED_NAMES

_CLIP_TIME_RE = re.compile(r"^(?:inf|\d+(?::\d{1,2}){0,2}(?:\.\d+)?)$", re.IGNORECASE)
_RATE_LIMIT_RE = re.compile(r"^\d+(?:\.\d+)?[KMGkmg]?$")
_PROXY_SCHEMES = frozenset({"http", "https", "socks4", "socks4a", "socks5", "socks5h"})


def validate_url(url: str) -> str:
    """Validate and normalize an HTTP(S) URL; raise ValueError if invalid."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("Please enter a video URL.")
    if cleaned.startswith("-"):
        raise ValueError("URL cannot start with '-'.")
    if any(ch.isspace() for ch in cleaned):
        raise ValueError("URL must not contain whitespace.")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL must start with http:// or https:// and include a valid host.")
    return cleaned


def extract_urls_from_text(text: str) -> list[str]:
    """Extract unique valid HTTP(S) URLs from multi-line or whitespace-delimited text."""
    seen: set[str] = set()
    urls: list[str] = []
    for line in (text or "").splitlines():
        token = line.strip()
        if not token:
            continue
        try:
            valid = validate_url(token)
        except ValueError:
            continue
        if valid not in seen:
            seen.add(valid)
            urls.append(valid)
    return urls


def sanitize_filename(
    name: str,
    fallback: str = "video",
    max_len: int = MAX_FILENAME_LEN,
) -> str:
    """Sanitize a string into a safe cross-platform/Windows filename stem."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "").strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        cleaned = fallback
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .")
        if not cleaned:
            cleaned = fallback
    stem = cleaned.split(".")[0].upper()
    if stem in WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def deduplicate_path(path: Path, reserved: set[Path] | None = None) -> Path:
    """Append a numeric suffix if path already exists on disk or in reserved set."""
    reserved_norm = {p.resolve() for p in reserved} if reserved else set()
    resolved = path.resolve()
    if not path.exists() and resolved not in reserved_norm:
        return path
    parent = path.parent
    stem = path.stem
    suffix = path.suffix
    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists() and candidate.resolve() not in reserved_norm:
            return candidate
        counter += 1


def validate_clip_time(value: str) -> str:
    """Validate clip start/end time string (SS, MM:SS, HH:MM:SS, or inf)."""
    cleaned = (value or "").strip()
    if not cleaned:
        return ""
    if not _CLIP_TIME_RE.match(cleaned):
        raise ValueError(
            f"Invalid clip timestamp '{cleaned}'. Use SS, MM:SS, HH:MM:SS, or inf."
        )
    return cleaned


def validate_rate_limit(value: str) -> str:
    """Validate yt-dlp rate limit syntax (e.g. 5M, 500K)."""
    cleaned = (value or "").strip()
    if not cleaned:
        return ""
    if not _RATE_LIMIT_RE.match(cleaned):
        raise ValueError(
            f"Invalid rate limit '{cleaned}'. Use a number optionally ending in K, M, or G."
        )
    return cleaned


def validate_proxy_url(value: str) -> str:
    """Validate optional proxy URL syntax."""
    cleaned = (value or "").strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in _PROXY_SCHEMES or not parsed.hostname:
        raise ValueError(
            f"Invalid proxy URL '{cleaned}'. Expected e.g. http://127.0.0.1:7890 or socks5://127.0.0.1:1080."
        )
    return cleaned


def parse_extra_args(raw: str) -> list[str]:
    """Split Windows/POSIX extra CLI flags cleanly, stripping outer quotes per token."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return []
    try:
        tokens = shlex.split(cleaned, posix=False)
    except ValueError:
        tokens = cleaned.split()
    normalized: list[str] = []
    for tok in tokens:
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'"):
            normalized.append(tok[1:-1])
        else:
            normalized.append(tok)
    return [t for t in normalized if t]


def extract_domain_referer(url: str) -> str:
    """Extract scheme://host/ origin from an HTTP(S) URL for use as Referer."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}/"


def redact_command_for_log(cmd: list[str]) -> str:
    """Format a CLI command for logging while masking proxy passwords and cookies."""
    masked: list[str] = []
    redact_kind: str | None = None
    for arg in cmd:
        if redact_kind == "proxy":
            masked.append(_mask_url_password(arg))
            redact_kind = None
            continue
        if redact_kind == "header":
            masked.append(_mask_cookie_header(arg))
            redact_kind = None
            continue
        if arg == "--proxy":
            redact_kind = "proxy"
            masked.append(arg)
        elif arg.startswith("--proxy="):
            masked.append(f"--proxy={_mask_url_password(arg.split('=', 1)[1])}")
        elif arg in ("--add-headers", "--add-header"):
            redact_kind = "header"
            masked.append(arg)
        elif arg.startswith(("--add-headers=", "--add-header=")):
            flag, val = arg.split("=", 1)
            masked.append(f"{flag}={_mask_cookie_header(val)}")
        else:
            masked.append(arg)
    return " ".join(masked)


def _mask_cookie_header(header: str) -> str:
    if header.lower().startswith("cookie:"):
        return "Cookie:***"
    return header


def _mask_url_password(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.password:
        return url
    user = parsed.username or ""
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    auth = f"{user}:***@" if user else "***@"
    return f"{parsed.scheme}://{auth}{host}{port}{parsed.path}"
