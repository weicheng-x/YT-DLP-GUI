"""Input validation, filename sanitization, and log redaction helpers."""

from __future__ import annotations

import math
import re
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
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError("URL must start with http:// or https:// and include a valid host.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Remove credentials from the link. Use authentication settings instead.")
    if parsed.port == 0 or any(ord(c) < 32 for c in cleaned):
        raise ValueError("Invalid URL. Check the address and port.")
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
        raise ValueError(f"Invalid clip timestamp '{cleaned}'. Use SS, MM:SS, HH:MM:SS, or inf.")
    return cleaned


def validate_rate_limit(value: str) -> str:
    """Validate yt-dlp rate limit syntax (e.g. 5M, 500K)."""
    cleaned = (value or "").strip()
    if not cleaned:
        return ""
    if not _RATE_LIMIT_RE.fullmatch(cleaned) or not 0 < float(cleaned.rstrip("KMGkmg")) < math.inf:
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
    try:
        invalid = parsed.port == 0
    except ValueError as exc:
        raise ValueError("Proxy port must be a number between 1 and 65535.") from exc
    if (
        invalid
        or parsed.scheme.lower() not in _PROXY_SCHEMES
        or not parsed.hostname
        or any(c.isspace() for c in cleaned)
    ):
        raise ValueError("Invalid proxy URL. Use an HTTP, HTTPS or SOCKS address.")
    return cleaned


def parse_extra_args(raw: str) -> list[str]:
    """Parse quoted fragments, including --key="a b", without a shell.

    Keep Windows backslashes literal except in a run before a double quote.
    An explicit empty value must not consume the next flag.
    """
    return [arg for arg, _, _ in argument_spans(raw)]


def argument_spans(raw: str) -> list[tuple[str, int, int]]:
    if "\0" in raw:
        raise ValueError("Custom arguments contain an invalid character.")
    tokens = []
    i = 0
    while i < len(raw):
        if raw[i].isspace():
            i += 1
            continue
        start = i
        word = []
        quote = ""
        while i < len(raw) and (quote or not raw[i].isspace()):
            c = raw[i]
            i += 1
            if c == "\\" and quote != "'":
                begin = i - 1
                while i < len(raw) and raw[i] == "\\":
                    i += 1
                count = i - begin
                if i < len(raw) and raw[i] == '"':
                    word.append("\\" * (count // 2))
                    if count % 2:
                        word.append('"')
                        i += 1
                else:
                    word.append("\\" * count)
            elif c == quote:
                quote = ""
            elif not quote and c in ("'", '"'):
                quote = c
            else:
                word.append(c)
        if quote:
            raise ValueError("Close the unfinished quote in Advanced → Custom arguments.")
        tokens.append(("".join(word), start, i))
    return tokens


def clip_seconds(value: str) -> float:
    value = validate_clip_time(value)
    if value.lower() == "inf":
        return float("inf")
    total = 0.0
    for index, part in enumerate(value.split(":")):
        amount = float(part or 0)
        if index and amount >= 60:
            raise ValueError("Use minutes and seconds from 00 to 59 after a colon.")
        total = total * 60 + amount
    if not math.isfinite(total):
        raise ValueError("Choose a finite clip time.")
    return total


_SECRET_OPTIONS = re.compile(
    r"(?:^|\s)(?:--(?:add-headers?|cookies|cookies-from-browser|proxy|username|password|video-password|"
    r"ap-password|client-certificate-password|twofactor|netrc-cmd|extractor-args)|-[up])(?:=|\s|$)"
    r"|(?:[?&]|\b)(?:token|authorization|key|signature|sig|cookie)\s*[:=]",
    re.IGNORECASE,
)


def contains_secrets(raw: str) -> bool:
    return bool(
        _SECRET_OPTIONS.search(raw)
        or re.search(r"(?:^|\s)-[pu]\S", raw)
        or re.search(r"(?:https?|socks[45]h?)://[^\s/]+@", raw, re.IGNORECASE)
    )


def safe_origin(url: str) -> str:
    try:
        parsed = urlparse(url)
        if not parsed.hostname:
            return "[private link]"
        return f"{parsed.scheme}://{parsed.hostname}/…"
    except ValueError:
        return "[private link]"


def redact_text(text: str) -> str:
    """Central display boundary for logs, errors and copied diagnostics."""
    text = re.sub(r"(?i)\b(?:https?|socks[45]h?|ftp)://[^\s<>]+", lambda m: safe_origin(m[0]), text)
    text = re.sub(
        r"(?im)(?:cookie|authorization|x-api-key|set-cookie|proxy-authorization|referer)\s*[:=].*",
        "[private header]",
        text,
    )
    text = re.sub(
        r"(?im)(?:--(?:add-headers?|password|video-password|cookies|netrc-cmd|proxy|extractor-args)|-p)(?:\s|=).*",
        "[private option]",
        text,
    )
    return re.sub(r"(?i)(token|signature|api[_-]?key|password|sig)=\S+", r"\1=***", text)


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
        if redact_kind == "secret":
            masked.append("***")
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
        elif re.match(r"^-[pu].+", arg):
            masked.append(arg[:2] + "***")
        elif contains_secrets(arg):
            flag, sep, _ = arg.partition("=")
            if not arg.startswith("-"):
                masked.append("***")
            elif sep:
                masked.append(flag + "=***")
            else:
                masked.append(flag)
                redact_kind = "secret"
        else:
            masked.append(redact_text(arg))
    return " ".join(masked)


def _mask_cookie_header(header: str) -> str:
    if header.lower().startswith("cookie:"):
        return "Cookie:***"
    return "[private header]"


def _mask_url_password(url: str) -> str:
    try:
        parsed = urlparse(url)
        port = f":{parsed.port}" if parsed.port else ""
    except ValueError:
        return "[invalid proxy]"
    if not parsed.password:
        return safe_origin(url)
    user = parsed.username or ""
    host = parsed.hostname or ""
    auth = f"{user}:***@" if user else "***@"
    return f"{parsed.scheme}://{auth}{host}{port}"
