"""Input validation, filename sanitization, and log redaction helpers."""

from __future__ import annotations

import math
import re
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


def split_links(raw: str) -> tuple[list[str], int, int]:
    """Return the batch's ordered links, duplicate count and invalid count."""
    seen: set[str] = set()
    valid: list[str] = []
    bad = duplicates = 0
    for line in raw.splitlines():
        tokens = line.split()
        # Also accept two copied URLs on the same line, never pieces of prose.
        if len(tokens) > 1 and any(not t.lower().startswith(("http://", "https://")) for t in tokens):
            bad += 1
            continue
        for text in tokens:
            try:
                link = validate_url(text)
            except ValueError:
                bad += 1
                continue
            if link in seen:
                duplicates += 1
                continue
            valid.append(link)
            seen.add(link)
    return valid, duplicates, bad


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


AUTH_OPTIONS = {
    "--add-header",
    "--add-headers",
    "--cookies",
    "--cookies-from-browser",
    "--username",
    "--password",
    "--video-password",
    "--ap-username",
    "--ap-password",
    "--twofactor",
    "--netrc",
    "--netrc-location",
    "--netrc-cmd",
    "--client-certificate",
    "--client-certificate-key",
    "--client-certificate-password",
    "-n",
    "-u",
    "-p",
    "-2",
}
_PRIVATE_OPTIONS = AUTH_OPTIONS | {"--proxy", "--geo-verification-proxy", "--extractor-args"}
_PRIVATE_OPTION = re.compile(
    r"""(?<!\S)["']?(?:-[up2]|(?:"""
    + "|".join(map(re.escape, sorted(_PRIVATE_OPTIONS)))
    + r""")(?=["'\s=]|$))"""
)
_SECRET_VALUE = re.compile(
    r"\b(?:token|authorization|api[_-]?key|key|signature|sig|cookie|password)\s*[:=]"
    r"|(?:https?|socks[45][ah]?)://[^\s/]+@",
    re.IGNORECASE,
)


def contains_secrets(raw: str) -> bool:
    # Check the tokens yt-dlp will actually see, including quoted or split flags.
    try:
        text = " ".join(parse_extra_args(raw))
    except ValueError:
        text = raw
    return bool(_PRIVATE_OPTION.search(text) or _SECRET_VALUE.search(text))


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
    text = re.sub(r"(?i)\b(?:https?|socks[45][ah]?|ftp)://[^\s<>]+", lambda m: safe_origin(m[0]), text)
    text = re.sub(
        r"(?im)(?:cookie|authorization|x-api-key|set-cookie|proxy-authorization|referer)\s*[:=].*",
        "[private header]",
        text,
    )
    if match := _PRIVATE_OPTION.search(text):
        text = text[: match.start()] + "[private option]"
    return re.sub(r"(?i)(token|signature|api[_-]?key|password|sig)=\S+", r"\1=***", text)


def extract_domain_referer(url: str) -> str:
    """Extract scheme://host/ origin from an HTTP(S) URL for use as Referer."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}/"
