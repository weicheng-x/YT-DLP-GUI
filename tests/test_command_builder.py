"""Tests for yt-dlp command generation (formats, subtitles, fallback, flags)."""

from __future__ import annotations

from pathlib import Path

from app.core.command_builder import build_analyze_command, build_download_command
from app.models import DownloadRequest, SubtitleFormat


def test_build_analyze_command_includes_double_dash_separator() -> None:
    cmd = build_analyze_command(
        "yt-dlp",
        "https://tver.jp/episodes/eps5ywfigm",
        cookie_mode="browser",
        cookie_browser="chrome",
        cookie_browser_profile="Profile 1",
        proxy="http://127.0.0.1:7890",
        force_ipv4=True,
    )
    assert cmd[-2:] == ["--", "https://tver.jp/episodes/eps5ywfigm"]
    assert "--cookies-from-browser" in cmd and "chrome:Profile 1" in cmd
    assert "--force-ipv4" in cmd


def test_combined_manual_sub_embed_omits_write_subs_by_default() -> None:
    req = DownloadRequest(
        url="https://tver.jp/episodes/eps5ywfigm",
        output_path=r"C:\Temp\out.mp4",
        mode="combined",
        video_format_id="hls-3401-1",
        audio_format_id="hls-ts_AUDIO-0_2",
        subtitle=SubtitleFormat(lang="ja", ext="vtt", is_auto=False),
        embed_subtitles=True,
        keep_external_subtitles=False,
        container_format="mp4",
    )
    cmd = build_download_command("yt-dlp", req, ffmpeg_exe="ffmpeg")
    assert "--embed-subs" in cmd
    assert "--write-subs" not in cmd
    assert "--sub-langs" in cmd and "ja" in cmd
    assert cmd[cmd.index("-f") + 1] == "hls-3401-1+hls-ts_AUDIO-0_2/hls-3401-1+bestaudio/bestvideo+bestaudio/best"
    assert cmd[-2:] == ["--", "https://tver.jp/episodes/eps5ywfigm"]


def test_combined_keep_external_subs_includes_write_subs() -> None:
    req = DownloadRequest(
        url="https://tver.jp/episodes/eps5ywfigm",
        output_path=r"C:\Temp\out.mkv",
        mode="combined",
        subtitle=SubtitleFormat(lang="ja", ext="vtt", is_auto=False),
        embed_subtitles=True,
        keep_external_subtitles=True,
    )
    cmd = build_download_command("yt-dlp", req)
    assert "--embed-subs" in cmd
    assert "--write-subs" in cmd


def test_auto_sub_fallback_for_direct_and_batch_downloads(tmp_path: Path) -> None:
    req = DownloadRequest(
        url="https://tver.jp/episodes/eps5ywfigm",
        output_path=str(tmp_path),
        mode="combined",
        subtitle=None,
        embed_subtitles=True,
        auto_sub_fallback=True,
        quality_preset="720",
        container_format="mp4",
    )
    cmd = build_download_command("yt-dlp", req)
    assert "--embed-subs" in cmd
    assert "all,-live_chat" in cmd
    assert "bestvideo[height<=720]+bestaudio/best[height<=720]/best" in cmd
    assert cmd[cmd.index("-o") + 1].endswith("%(title)s.%(ext)s")


def test_subtitle_only_mode() -> None:
    req = DownloadRequest(
        url="https://example.com/v",
        output_path=r"C:\Temp\v.mkv",
        mode="subtitle",
        subtitle=SubtitleFormat(lang="en", is_auto=True),
    )
    cmd = build_download_command("yt-dlp", req)
    assert "--skip-download" in cmd
    assert "--write-auto-subs" in cmd
    assert "en" in cmd


def test_batch_audio_quality_presets_and_subtitle_modes(tmp_path: Path) -> None:
    req_med = DownloadRequest(
        url="https://example.com/v1",
        output_path=str(tmp_path),
        quality_preset="1080",
        audio_quality_preset="medium",
        auto_sub_fallback=True,
        embed_subtitles=False,
    )
    cmd_med = build_download_command("yt-dlp", req_med)
    assert (
        cmd_med[cmd_med.index("-f") + 1]
        == "bestvideo[height<=1080]+bestaudio[abr<=128]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best"
    )
    assert "--write-subs" in cmd_med
    assert "--embed-subs" not in cmd_med
    assert "all,-live_chat" in cmd_med

    req_video_only = DownloadRequest(
        url="https://example.com/v2",
        output_path=str(tmp_path),
        quality_preset="720",
        audio_quality_preset="none",
        auto_sub_fallback=False,
        embed_subtitles=False,
    )
    cmd_vo = build_download_command("yt-dlp", req_video_only)
    assert cmd_vo[cmd_vo.index("-f") + 1] == "bestvideo[height<=720]/bestvideo"
    assert "--write-subs" not in cmd_vo
    assert "--embed-subs" not in cmd_vo

    req_audio_med = DownloadRequest(
        url="https://example.com/v3",
        output_path=str(tmp_path),
        quality_preset="audio",
        audio_quality_preset="medium",
    )
    cmd_am = build_download_command("yt-dlp", req_audio_med)
    assert cmd_am[cmd_am.index("-f") + 1] == "bestaudio[abr<=128]/bestaudio/best"
