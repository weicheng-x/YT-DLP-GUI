"""Planning and argument contracts shared by the editor and the batch dialog."""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError, replace
from unittest.mock import patch

import pytest

from app.config import AppConfig
from app.core.arguments import review_arguments
from app.core.command_builder import build_download_command
from app.core.planner import DownloadOptions, Tools, matching_subtitles, plan_download
from app.core.preview import preview
from app.core.progress_parser import apply_aria2_line, detect_stream_stage
from app.core.validation import (
    parse_extra_args,
    redact_text,
    validate_proxy_url,
    validate_rate_limit,
)
from app.models import (
    AudioFormat,
    CapturedStream,
    ProgressInfo,
    SubtitleFormat,
    VideoFormat,
    VideoInfo,
)

URL = "https://media.example.org/watch/1"


def info() -> VideoInfo:
    return VideoInfo(
        url=URL,
        title="Clip",
        duration=60,
        video_formats=[VideoFormat("v1", "mp4", 1920, 1080), VideoFormat("v2", "mp4", 1280, 720)],
        audio_formats=[AudioFormat("a1", "m4a", "mp4a", 160), AudioFormat("a2", "m4a", "mp4a", 128)],
        subtitles=[
            SubtitleFormat("ja", "Japanese", "vtt"),
            SubtitleFormat("en", "English", "srt", True),
        ],
    )


def test_fast_plan_is_immutable_and_uses_one_ytdlp_invocation(tmp_path):
    opts = DownloadOptions(str(tmp_path), quality="720", audio_quality="medium")
    cfg = AppConfig()
    req = plan_download(cfg, opts, URL, info())
    cfg.default_container = "mp4"
    with pytest.raises(FrozenInstanceError):
        req.mode = "audio"
    assert req.container_format == "mkv" and req.separate_inputs
    cmd = build_download_command("yt-dlp", req, "ffmpeg")
    assert cmd[cmd.index("-f") + 1] == "v2,a2"
    assert cmd.count(URL) == 1 and "--no-overwrites" in cmd and "--force-overwrites" not in cmd
    for arg in ("--convert-subs", "--remux-video", "--embed-subs", "--merge-output-format"):
        assert arg not in cmd
    for other in (
        replace(opts, extra="--retries 3"),
        replace(opts, clip=True, start="0", end="00:30"),
        replace(opts, thumbnail=True),
    ):
        assert not plan_download(cfg, other, URL, info()).separate_inputs
    cfg.embed_metadata = True
    assert not plan_download(cfg, opts, URL, info()).separate_inputs


def test_manual_caps_and_track_selection(tmp_path):
    data = info()
    opts = DownloadOptions(str(tmp_path), quality="720")
    with pytest.raises(ValueError, match="quality"):
        plan_download(AppConfig(), replace(opts, video_id="v1"), URL, data)
    with pytest.raises(ValueError, match="limit"):
        plan_download(AppConfig(), replace(opts, quality="480"), URL, data)
    with pytest.raises(ValueError, match="link"):
        plan_download(AppConfig(), opts, URL + "2", data)
    with pytest.raises(ValueError, match="different"):
        plan_download(AppConfig(), opts, URL + "2", captured=CapturedStream(URL, URL))
    cmd = build_download_command("tool", plan_download(AppConfig(), opts, URL))
    assert cmd[cmd.index("-f") + 1].endswith("/best[height<=720]")
    assert "--print" in cmd and "--ignore-config" in cmd


def test_manual_and_generated_captions(tmp_path):
    data = info()
    assert matching_subtitles(data.subtitles, "auto") == [data.subtitles[0]]
    assert matching_subtitles(data.subtitles, "en") == []
    assert matching_subtitles(data.subtitles, "en", True) == [data.subtitles[1]]
    opts = DownloadOptions(str(tmp_path), subtitle=data.subtitles[1], sidecar=True)
    req = plan_download(AppConfig(), opts, URL, data)
    cmd = build_download_command("tool", req)
    assert "--write-auto-subs" in cmd and "--write-subs" not in cmd
    assert req.keep_external_subtitles and req.custom_mux
    with pytest.raises(ValueError, match="language"):
        plan_download(
            AppConfig(),
            replace(opts, subtitle=None, language="all,-live_chat", captions="burn"),
            URL,
            data,
        )
    with pytest.raises(ValueError, match="matching"):
        plan_download(
            AppConfig(), replace(opts, mode="subtitle", subtitle=None, language="zh"), URL, data
        )


@pytest.mark.parametrize(
    "selector,expected",
    [
        ("all,-en", ["ja"]),
        ("en, -en, ja", ["ja"]),
        ("all,-e.*", ["ja"]),
        ("-en,all", ["en", "ja"]),
        ("all,-en,en", ["ja", "en"]),
        ("all,-.*", []),
        ("en,JA", ["en", "ja"]),
    ],
)
def test_subtitle_filters_respect_order_and_exclusions(selector, expected):
    tracks = [SubtitleFormat("en", is_auto=True), SubtitleFormat("ja"), SubtitleFormat("en")]
    matches = matching_subtitles(tracks, selector, True)
    assert [s.lang for s in matches] == expected and not any(s.is_auto for s in matches)


def test_multi_language_preview_and_permanent_captions(tmp_path):
    data = info()
    data.subtitles = [SubtitleFormat("zh-Hans"), SubtitleFormat("zh-Hant"), SubtitleFormat("en")]
    opts = DownloadOptions(str(tmp_path), language="zh.*", sidecar=True)
    result = preview(opts, AppConfig(), data)
    assert "2 SRT tracks" in result.detail
    assert result.sidecar == "Clip.zh-Hans.srt  + 1 more"
    only = preview(replace(opts, mode="subtitle", captions="separate"), AppConfig(), data)
    assert only.filename == result.sidecar and only.detail == "2 SRT files"
    assert preview(replace(opts, language="all,-zh.*"), AppConfig(), data).sidecar == "Clip.en.srt"
    with pytest.raises(ValueError, match="one subtitle language"):
        plan_download(AppConfig(), replace(opts, captions="burn"), URL, data)


def test_invalid_language_filter_has_an_actionable_error(tmp_path):
    for pattern in ("all,-[", "en{1000000000000000}"):
        opts = DownloadOptions(str(tmp_path), language=pattern)
        assert matching_subtitles(info().subtitles, pattern) == []
        with pytest.raises(ValueError, match="language pattern"):
            plan_download(AppConfig(), opts, URL, info())


@pytest.mark.parametrize(
    "captions,sidecar",
    [("separate", False), ("external", False), ("windows", True), ("original", True)],
)
def test_sponsor_cuts_preserve_separate_subtitles_and_warn(tmp_path, captions, sidecar):
    cfg = AppConfig(sponsorblock_remove=True, embed_metadata=True)
    opts = DownloadOptions(str(tmp_path), captions=captions, sidecar=sidecar, language="ja")
    data = info()
    req = plan_download(cfg, opts, URL, data)
    cmd = build_download_command("yt-dlp", req)
    assert cmd[cmd.index("--sponsorblock-remove") + 1] == "sponsor"
    assert cmd[cmd.index("--sub-langs") + 1] == "ja"
    assert "--write-subs" in cmd and "--skip-download" not in cmd
    assert ("--embed-subs" in cmd) == sidecar
    assert ("--convert-subs" in cmd) == (captions in ("separate", "windows"))
    output = preview(opts, cfg, data)
    assert output.sidecar and "SponsorBlock" in output.note and "sync" in output.note


@pytest.mark.parametrize("captions", ["windows", "original"])
def test_sponsor_cuts_keep_the_selected_automatic_track_for_both_outputs(tmp_path, captions):
    data = info()
    cfg = AppConfig(sponsorblock_remove=True)
    opts = DownloadOptions(str(tmp_path), captions=captions, subtitle=data.subtitles[1], sidecar=True)
    req = plan_download(cfg, opts, URL, data)
    cmd = build_download_command("yt-dlp", req)
    assert req.custom_mux and req.keep_external_subtitles and not req.separate_inputs
    assert "--sponsorblock-remove" in cmd and "--write-auto-subs" in cmd
    assert "--write-subs" not in cmd and "--embed-subs" not in cmd
    embedded = plan_download(cfg, replace(opts, sidecar=False), URL, data)
    assert "--embed-subs" in build_download_command("yt-dlp", embedded)


def test_sponsor_warning_only_applies_to_separate_files_with_active_cuts(tmp_path):
    cfg = AppConfig(sponsorblock_remove=True)
    opts = DownloadOptions(str(tmp_path), captions="separate", language="ja")
    data = info()
    for settings, options in (
        (replace(cfg, sponsorblock_remove=False), opts),
        (replace(cfg, fast_postprocess=True), opts),
        (cfg, replace(opts, mode="subtitle")),
        (cfg, replace(opts, mode="video")),
    ):
        assert not preview(options, settings, data).note
        cmd = build_download_command("yt-dlp", plan_download(settings, options, URL, data))
        assert "--sponsorblock-remove" not in cmd
    for captions in ("windows", "original", "off"):
        assert not preview(replace(opts, captions=captions), cfg, data).note
    missing = preview(replace(opts, language="fr"), cfg, data)
    assert "No matching captions" in missing.note and not missing.sidecar
    for incompatible in (replace(opts, clip=True, end="10"), replace(opts, captions="burn")):
        with pytest.raises(ValueError, match="sponsor cuts"):
            plan_download(cfg, incompatible, URL, data)


@pytest.mark.parametrize(
    "start,end", [("1:90", ""), ("0", "0"), ("50", "20"), ("00:03", "1:03"), ("inf", ""), ("", "")]
)
def test_invalid_clip_fails_before_enqueuing(tmp_path, start, end):
    with pytest.raises(ValueError):
        plan_download(
            AppConfig(), DownloadOptions(str(tmp_path), clip=True, start=start, end=end), URL, info()
        )


def test_arguments_windows_paths_empty_and_conflict(tmp_path):
    raw = r'--cookies "C:\Documents and Settings\profile.txt" --user-agent="My Program" --client-certificate-password ""'
    args = parse_extra_args(raw)
    assert args[1] == r"C:\Documents and Settings\profile.txt"
    assert args[-1] == "" and args[2] == "--user-agent=My Program"
    assert parse_extra_args(r'--cookies="D:\My Files\cookie jar.txt"') == [
        r"--cookies=D:\My Files\cookie jar.txt"
    ]
    with pytest.raises(ValueError):
        parse_extra_args('--cookies "broken argument')
    review = review_arguments("--remux-video mp4 --retries 3 --limit-rate 2M", container="mkv")
    assert review.conflict and review.without_conflicts == "--retries 3 --limit-rate 2M"
    assert review.rate == "2M" and review.tokens == ("--retries", "3")
    custom = plan_download(
        AppConfig(),
        DownloadOptions(
            str(tmp_path), extra='-f "bv[height<=480]+ba/b" --limit-rate=2M', allow_format=True
        ),
        URL,
        info(),
    )
    cmd = build_download_command("tool", custom)
    assert cmd.count("-f") == 1 and cmd.count("--limit-rate") == 1
    assert cmd[cmd.index("-f") + 1] == "bv[height<=480]+ba/b"


@pytest.mark.parametrize(
    "args",
    [
        "-o elsewhere",
        "-ofile=%(id)s",
        "--paths=F:",
        "--exec foo",
        "--exe foo",
        "--print after_move:x",
        "-s",
        "--config-locations x",
        "--force-overwrites",
        "--cookies secrets.txt",
        "--twofactor 123456",
        "-2123456",
        "--ap-password dummy",
        "--client-certificate-key file",
        "--netrc",
        "--pass dummy",
        "--load-info-json name",
        "--alias x y",
        "--retries 3 https://media.example.org/video",
    ],
)
def test_managed_and_private_options_are_rejected(args):
    with pytest.raises(ValueError):
        review_arguments(args, container="mkv", captured=True)


def test_invalid_ports_rates_and_displayed_secrets():
    for text in ("http://proxy:bad", "https://proxy:0", "https://proxy:65536"):
        with pytest.raises(ValueError):
            validate_proxy_url(text)
    with pytest.raises(ValueError):
        validate_rate_limit("0M")
    assert "secret" not in redact_text("https://abc.example/path/secret?token=secret Cookie: secret")
    for item in (
        "--add-headers Authorization: secret",
        "--password=secret",
        "-psecret",
        "https://a.org/x?x=secret",
    ):
        assert "secret" not in redact_text(item)
    progress = ProgressInfo()
    assert apply_aria2_line("[#a 1MiB/5MiB(20%) CN:1 DL:2.5MiB ETA:1s]", progress)
    assert progress.speed_bytes == 2.5 * 2**20
    assert detect_stream_stage("D:/audio files/clip.mp4") == "Video"


def test_config_migration_does_not_mutate_old_install(tmp_path, monkeypatch):
    from app import __version__

    old = tmp_path / "config.json"
    data = json.dumps(
        {
            "config_version": 2,
            "force_overwrite": True,
            "embed_subtitles": False,
            "default_container": "mp4",
            "extra_args": "--retries 5",
            "max_concurrent_downloads": 50,
        }
    )
    old.write_text(data, encoding="utf8")
    (tmp_path / "yt-dlp-gui.exe").touch()
    (tmp_path / "yt-dlp-gui-firefox-extension.zip").touch()
    new = tmp_path / "new" / "config.json"
    monkeypatch.delenv("YT_DLP_GUI_CONFIG_DIR")
    with (
        patch("app.config.app_base_dir", return_value=tmp_path / ("v" + __version__)),
        patch.object(AppConfig, "config_file_path", return_value=new),
    ):
        cfg = AppConfig.load()
        assert cfg.review_imported_args and cfg.default_container == "mp4"
        assert cfg.caption_mode == "off" and cfg.collision == "keep"
        assert cfg.max_concurrent_downloads == 6
        cfg.proxy = "http://user:secret@host:8000"
        cfg.extra_args = "--add-headers 'Cookie: secret'"
        assert cfg.save()
        assert not {"force_overwrite", "embed_subtitles"}.intersection(json.loads(new.read_text()))
        assert "secret" not in new.read_text() and old.read_text() == data
        before = new.read_bytes()
        with patch("app.config.os.replace", side_effect=OSError("disk full")):
            assert not cfg.save()
        assert new.read_bytes() == before


def test_missing_dependencies_are_explained(tmp_path):
    req = plan_download(AppConfig(), DownloadOptions(str(tmp_path)), URL)
    for tools, name in ((Tools(""), "yt-dlp"), (Tools("yt"), "FFmpeg"), (Tools("yt", "ff"), "FFprobe")):
        with pytest.raises(ValueError, match=name):
            tools.check(req)


def test_private_capture_ignores_profile_and_sensitive_metadata_settings(tmp_path):
    cfg = AppConfig(
        cookie_mode="browser", cookie_browser="firefox", mimic_firefox=True, embed_metadata=True
    )
    opts = DownloadOptions(str(tmp_path))
    stream = CapturedStream("https://video.example.com/master.m3u8?token=private", URL)
    req = plan_download(cfg, opts, URL, captured=stream)
    private = build_download_command("yt-dlp", req)
    assert req.captured and not req.embed_metadata
    assert "--no-embed-info-json" in private and "--no-write-info-json" in private
    assert not {
        "--cookies",
        "--cookies-from-browser",
        "--add-headers",
        "--embed-metadata",
        "--impersonate",
    }.intersection(private)
    ordinary = build_download_command("yt-dlp", plan_download(cfg, opts, URL))
    assert "--embed-metadata" in ordinary and "--cookies-from-browser" in ordinary
    for flag in ("--username someone", "-psecret", "--embed-info-json", "--write-info-json"):
        with pytest.raises(ValueError):
            plan_download(cfg, replace(opts, extra=flag), URL, captured=stream)


def test_preview_and_plan_agree_on_video_when_audio_is_selected(tmp_path):
    data = info()
    data.video_formats[0].has_audio = True
    opts = DownloadOptions(str(tmp_path), audio_id="a1")
    cfg = AppConfig()
    assert plan_download(cfg, opts, URL, data).video_format_id == "v2"
    assert "720p" in preview(opts, cfg, data).detail
