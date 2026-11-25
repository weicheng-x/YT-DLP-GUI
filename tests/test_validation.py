"""Tests for URL validation, filename sanitization, deduplication, and log redaction."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.validation import (
    deduplicate_path,
    extract_urls_from_text,
    parse_extra_args,
    redact_command_for_log,
    sanitize_filename,
    validate_clip_time,
    validate_proxy_url,
    validate_rate_limit,
    validate_url,
)


def test_validate_url_valid_and_invalid() -> None:
    assert validate_url("  https://tver.jp/episodes/eps5ywfigm  ") == "https://tver.jp/episodes/eps5ywfigm"
    with pytest.raises(ValueError):
        validate_url("")
    with pytest.raises(ValueError):
        validate_url("--exec calc.exe")
    with pytest.raises(ValueError):
        validate_url("ftp://example.com/file")
    with pytest.raises(ValueError):
        validate_url("https://example.com/has space")


def test_extract_urls_from_text_deduplicates_and_filters() -> None:
    raw = (
        "https://tver.jp/episodes/a\n"
        "not-a-url\n"
        "  https://tver.jp/episodes/b  \n"
        "https://tver.jp/episodes/a\n"
        "--bad-flag\n"
    )
    assert extract_urls_from_text(raw) == [
        "https://tver.jp/episodes/a",
        "https://tver.jp/episodes/b",
    ]


def test_sanitize_filename_handles_reserved_and_length() -> None:
    assert sanitize_filename("CON") == "_CON"
    assert sanitize_filename("nul.txt") == "_nul.txt"
    assert sanitize_filename('a<b>c:d/e\\f|g?h*i') == "a_b_c_d_e_f_g_h_i"
    assert sanitize_filename("   ...  ", fallback="untitled") == "untitled"
    long_title = "x" * 250
    assert len(sanitize_filename(long_title)) <= 160


def test_deduplicate_path(tmp_path: Path) -> None:
    target = tmp_path / "video.mkv"
    assert deduplicate_path(target) == target
    target.write_text("existing", encoding="utf-8")
    assert deduplicate_path(target) == tmp_path / "video (1).mkv"
    reserved = {tmp_path / "video (1).mkv"}
    assert deduplicate_path(target, reserved=reserved) == tmp_path / "video (2).mkv"


def test_validate_clip_time_and_rate_and_proxy() -> None:
    assert validate_clip_time("") == ""
    assert validate_clip_time("00:05:30.5") == "00:05:30.5"
    assert validate_clip_time("inf") == "inf"
    with pytest.raises(ValueError):
        validate_clip_time("abc")

    assert validate_rate_limit("5M") == "5M"
    assert validate_rate_limit("1.5G") == "1.5G"
    with pytest.raises(ValueError):
        validate_rate_limit("5MB/s")

    assert validate_proxy_url("socks5://127.0.0.1:1080") == "socks5://127.0.0.1:1080"
    with pytest.raises(ValueError):
        validate_proxy_url("127.0.0.1:7890")


def test_parse_extra_args_strips_quotes_and_redacts_proxy() -> None:
    args = parse_extra_args('--user-agent "Mozilla/5.0" --geo-bypass')
    assert args == ["--user-agent", "Mozilla/5.0", "--geo-bypass"]
    redacted = redact_command_for_log(
        ["yt-dlp", "--proxy", "http://alice:s3cr3t@127.0.0.1:8080", "--", "https://tver.jp"]
    )
    assert "s3cr3t" not in redacted
    assert "alice:***@127.0.0.1:8080" in redacted
