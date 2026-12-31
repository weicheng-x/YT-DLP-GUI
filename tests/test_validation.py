"""Tests for URL validation, filename sanitization, batch links and log redaction."""

from __future__ import annotations

import pytest

from app.core.validation import (
    contains_secrets,
    parse_extra_args,
    redact_text,
    sanitize_filename,
    split_links,
    validate_clip_time,
    validate_proxy_url,
    validate_rate_limit,
    validate_url,
)


def test_validate_url_valid_and_invalid() -> None:
    assert (
        validate_url("  https://tver.jp/episodes/eps5ywfigm  ") == "https://tver.jp/episodes/eps5ywfigm"
    )
    with pytest.raises(ValueError):
        validate_url("")
    with pytest.raises(ValueError):
        validate_url("--exec calc.exe")
    with pytest.raises(ValueError):
        validate_url("ftp://example.com/file")
    with pytest.raises(ValueError):
        validate_url("https://example.com/has space")


def test_batch_links_deduplicate_and_filter() -> None:
    raw = (
        "https://tver.jp/episodes/a\n"
        "not-a-url\n"
        "  https://tver.jp/episodes/b  \n"
        "https://tver.jp/episodes/a\n"
        "--bad-flag\n"
    )
    assert split_links(raw) == (["https://tver.jp/episodes/a", "https://tver.jp/episodes/b"], 1, 2)


def test_sanitize_filename_handles_reserved_and_length() -> None:
    assert sanitize_filename("CON") == "_CON"
    assert sanitize_filename("nul.txt") == "_nul.txt"
    assert sanitize_filename("a<b>c:d/e\\f|g?h*i") == "a_b_c_d_e_f_g_h_i"
    assert sanitize_filename("   ...  ", fallback="untitled") == "untitled"
    long_title = "x" * 250
    assert len(sanitize_filename(long_title)) <= 160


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
    assert not contains_secrets('--user-agent "Mozilla/5.0" --geo-bypass')
    for scheme in ("http", "socks4a", "socks5h"):
        proxy = f"{scheme}://alice:s3cr3t@127.0.0.1:8080"
        assert contains_secrets(proxy)
        assert "alice" not in redact_text(proxy) and "s3cr3t" not in redact_text(proxy)


@pytest.mark.parametrize(
    "raw",
    [
        '"--password" secret',
        "'--ap-username=secret'",
        "--ap-password secret",
        "--client-certificate-password=secret",
        "--twofactor secret",
        "-2secret",
        '"-psecret"',
        "-u secret",
        '--add-headers "X-Example: secret"',
        '--cookies-from-browser "firefox:secret"',
    ],
)
def test_private_arguments_stay_out_of_defaults_and_logs(raw: str) -> None:
    assert contains_secrets(raw)
    assert "secret" not in redact_text("ERROR: " + raw)
