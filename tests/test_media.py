"""Regressions for local conversion, stream selection and verification."""

from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.core.media import (
    av_signature,
    check_media,
    clip_srt,
    copy_command,
    language_tag,
    mux_command,
    text_tracks,
)
from app.core.planner import Tools
from app.models import DownloadRequest, JobState
from app.services.execution import MediaOperation, build_copy_request
from app.services.process_utils import ProcessControl
from app.services.workers import AnalyzeWorker

VIDEO = {"index": 1, "codec_type": "video", "codec_name": "h264", "height": 720}
AUDIO = {"index": 2, "codec_type": "audio", "codec_name": "aac"}
SUB = {"index": 3, "codec_type": "subtitle", "codec_name": "subrip", "tags": {"language": "jpn"}}
PIC = {"index": 0, "codec_type": "video", "codec_name": "mjpeg", "disposition": {"attached_pic": 1}}
REQ = DownloadRequest("https://example.org/video", "test.mkv", caption_mode="windows")


def media(*streams):
    return {"streams": [*streams], "format": {"format_name": "matroska,webm"}}


def test_copy_detects_available_text_only_and_skips_cover_art():
    data = media(
        PIC,
        VIDEO,
        AUDIO,
        SUB,
        dict(AUDIO, index=4, codec_name="opus"),
        dict(SUB, index=5, codec_name="hdmv_pgs_subtitle"),
    )
    assert av_signature(data) == ("h264", ("aac", "opus"))
    assert [(track.index, track.supported) for track in text_tracks(data)] == [(3, True), (5, False)]
    assert check_media(REQ, data, ["jpn"]) == []
    assert check_media(replace(REQ, mode="audio"), media(PIC, AUDIO), []) == []


@pytest.mark.parametrize(
    ("req", "streams", "tags", "message"),
    [
        (REQ, [PIC, AUDIO], [], "no video"),
        (REQ, [VIDEO], [], "no audio"),
        (replace(REQ, mode="audio"), [VIDEO, AUDIO], [], "audio-only"),
        (replace(REQ, mode="video"), [VIDEO, AUDIO], [], "still has audio"),
        (replace(REQ, quality_preset="480"), [VIDEO, AUDIO], [], "quality limit"),
        (replace(REQ, mode="copy"), [VIDEO, AUDIO], [], "missing the requested"),
        (REQ, [VIDEO, AUDIO, SUB], ["eng"], "language changed"),
        (REQ, [VIDEO, AUDIO, dict(SUB, codec_name="webvtt")], ["jpn"], "missing the requested"),
        (replace(REQ, container_format="mp4"), [VIDEO, AUDIO], [], "MP4"),
    ],
)
def test_rejects_false_success(req, streams, tags, message):
    with pytest.raises(ValueError, match=message):
        check_media(req, media(*streams), tags)


def test_windows_missing_optional_text_is_explicit():
    assert check_media(REQ, media(VIDEO, AUDIO), []) == ["No matching subtitles were available."]


def test_one_pass_mux_and_explicit_burn(tmp_path):
    video, audio = [tmp_path / n for n in ("video.mp4", "audio.m4a")]
    subs = [("ja-JP", tmp_path / "captions.ja.vtt"), ("en", tmp_path / "captions.en.srt")]
    cmd = mux_command("ffmpeg", REQ, [video, audio], subs, tmp_path / "out.mkv")
    assert [cmd[i + 1] for i, v in enumerate(cmd) if v == "-map"] == [
        "0:V:0",
        "1:a:0",
        "2:s:0",
        "3:s:0",
    ]
    assert cmd.count("-i") == 4 and cmd[cmd.index("-c") + 1] == "copy" and "-c:v" not in cmd
    assert cmd[cmd.index("-c:s") + 1] == "srt" and "language=jpn" in cmd and "language=eng" in cmd
    burn = replace(REQ, caption_mode="burn")
    with pytest.raises(ValueError, match="one available"):
        mux_command("ffmpeg", burn, [video, audio], subs, tmp_path / "out.mkv")
    cmd = mux_command("ffmpeg", burn, [video, audio], subs[:1], tmp_path / "out.mkv")
    assert cmd.count("-i") == 2 and "subtitles=burn.srt" in cmd and "libx264" in cmd


def test_copy_is_local_uses_new_name_and_preserves_all_audio(tmp_path: Path):
    src = tmp_path / "Title with dots.2.mp4"
    src.touch()
    request = build_copy_request(src, tmp_path, 3, "ja")
    out = Path(request.output_path)
    cmd = copy_command("ffmpeg", request, out)
    assert out.name == "Title with dots.2.windows.mkv"
    assert "-n" in cmd and "-y" not in cmd and "0:a?" in cmd and "0:3" in cmd and "0:V:0" in cmd
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
    assert cmd[cmd.index("-c") + 1] == "copy" and "language=jpn" in cmd
    with pytest.raises(ValueError, match="text track"):
        build_copy_request(src, tmp_path, None, "ja")
    external = tmp_path / "Some subtitles.srt"
    external.touch()
    cmd = copy_command("ffmpeg", build_copy_request(src, tmp_path, None, "ja", external), out)
    assert "1:s:0" in cmd and cmd.count("-protocol_whitelist") == 2


@pytest.mark.parametrize(
    ("lang", "code"),
    [("zh-Hant", "chi"), ("ja_JP", "jpn"), ("fra", "fre"), ("und", "und"), ("", "und")],
)
def test_uses_matroska_language_codes(lang, code):
    assert language_tag(lang) == code


def test_srt_clips_crossing_cues_and_renumbers_unicode():
    srt = (
        "1\r\n00:00:00,000 --> 00:00:01,000\r\nEarlier\r\n\r\n"
        "2\r\n00:00:01,900 --> 00:00:04,000\r\nこんにちは\r\nHello\r\n\r\n"
        "3\r\n00:00:05,001 --> 00:00:07,000\r\nLater\r\n"
    )
    assert clip_srt(srt, 2, 6) == (
        "1\n00:00:00,000 --> 00:00:02,000\nこんにちは\nHello\n\n"
        "2\n00:00:03,001 --> 00:00:04,000\nLater\n\n"
    )
    assert clip_srt(srt, 7, float("inf")) == ""
    assert "00:00:02,000" in clip_srt(srt, 5, float("inf"))


def test_burn_requires_filter_before_downloading(tmp_path):
    control = Mock(spec=ProcessControl)
    control.run.return_value = " ... subtitles_missing V->V (unavailable)"
    op = MediaOperation(
        replace(REQ, output_path=str(tmp_path), caption_mode="burn"),
        Tools("yt-dlp", "ffmpeg", "ffprobe"),
        control,
        Mock(),
        Mock(),
    )
    result = op.run()
    assert result.state == JobState.FAILED and "libass" in result.message
    control.run.assert_called_once_with(["ffmpeg", "-hide_banner", "-filters"], timeout=10)
    assert not list(tmp_path.iterdir())


def test_empty_metadata_cannot_accept_capture_and_close_browser(monkeypatch):
    worker = AnalyzeWorker(["yt-dlp"], "https://example.org/video", captured=True)
    monkeypatch.setattr(worker.control, "run", lambda *a, **kw: '{"entries":[]}')
    worker.run()
    assert worker.info is None and "capture again" in worker.error
    assert not worker.cmd and not worker.url
