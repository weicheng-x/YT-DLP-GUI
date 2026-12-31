"""Tests for Mimic Firefox Session CLI generation, referer extraction, and env probe."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from app.core.command_builder import build_analyze_command, build_download_command
from app.core.validation import extract_domain_referer, redact_text
from app.models import DownloadRequest
from app.services.firefox_env import (
    check_firefox_impersonate_support,
    probe_firefox_env,
)


def test_extract_domain_referer() -> None:
    assert extract_domain_referer("https://example.co.jp/watch/123?a=1") == "https://example.co.jp/"
    assert extract_domain_referer("http://sub.site.org:8080/video") == "http://sub.site.org:8080/"
    assert extract_domain_referer("not a url") == ""


def test_mimic_firefox_cli_flags_and_no_duplicate_cookies_from_browser() -> None:
    cmd = build_analyze_command(
        "yt-dlp",
        "https://video.example.com/ep/1",
        cookie_mode="browser",
        cookie_browser="chrome",
        mimic_firefox=True,
    )
    assert cmd.count("--cookies-from-browser") == 1
    assert cmd[cmd.index("--cookies-from-browser") + 1] == "firefox"
    assert cmd[cmd.index("--impersonate") + 1] == "firefox"
    assert cmd[cmd.index("--referer") + 1] == "https://video.example.com/"


def test_referer_and_redaction_of_explicit_private_arguments() -> None:
    req = DownloadRequest(
        url="https://cdn.example.com/master.m3u8",
        output_path=r"C:\Temp\out.mkv",
        custom_referer="https://player.example.com/",
        arguments=(
            "--user-agent",
            "Mozilla/5.0 TestAgent",
            "--add-headers",
            "Cookie:sid=secret_val; token=999",
        ),
    )
    cmd = build_download_command("yt-dlp", req)
    assert cmd[cmd.index("--referer") + 1] == "https://player.example.com/"
    assert cmd[cmd.index("--user-agent") + 1] == "Mozilla/5.0 TestAgent"
    redacted = redact_text("WARNING: " + cmd[cmd.index("--add-headers") + 1])
    assert "secret_val" not in redacted
    assert "[private header]" in redacted


def test_support_comes_from_the_selected_executable() -> None:
    with patch("app.services.firefox_env.subprocess.run") as run:
        assert not check_firefox_impersonate_support("")
        run.assert_not_called()
        run.return_value.returncode = 0
        run.return_value.stdout = "Client OS Source\nFirefox-155 Windows-10 curl_cffi\n"
        assert check_firefox_impersonate_support("selected.exe")
        assert run.call_args.args[0] == [
            "selected.exe",
            "--ignore-config",
            "--list-impersonate-targets",
        ]
        run.return_value.returncode = 1
        assert not check_firefox_impersonate_support("selected.exe")
        run.return_value.returncode = 0
        run.return_value.stdout = "Firefox - curl_cffi (unavailable)\nChrome Windows-10 curl_cffi"
        assert not check_firefox_impersonate_support("selected.exe")


def test_probe_firefox_env_states(tmp_path: Path) -> None:
    profile = tmp_path / "abc.default-release"
    profile.mkdir()
    (profile / "cookies.sqlite").write_text("", encoding="utf-8")

    with (
        patch("app.services.firefox_env.check_firefox_impersonate_support", return_value=True),
        patch("app.services.firefox_env.find_firefox_profiles", return_value=[profile]),
        patch("app.services.firefox_env.is_firefox_db_locked", return_value=False),
    ):
        status = probe_firefox_env("yt-dlp")
        assert status.has_warning is False
        assert "Ready" in status.detail

    with (
        patch("app.services.firefox_env.check_firefox_impersonate_support", return_value=False),
        patch("app.services.firefox_env.find_firefox_profiles", return_value=[profile]),
        patch("app.services.firefox_env.is_firefox_db_locked", return_value=True),
    ):
        status = probe_firefox_env("yt-dlp")
        assert status.has_warning is True
        assert "curl_cffi" in status.detail
        assert "lock" in status.detail.lower()
