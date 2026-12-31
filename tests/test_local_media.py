"""Opt-in, fully local integration. No accounts or public media needed."""

import functools
import hashlib
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.config import AppConfig
from app.core.command_builder import build_analyze_command
from app.core.format_parser import parse_video_info
from app.core.media import text_tracks
from app.core.planner import DownloadOptions, Tools, plan_download
from app.models import JobState
from app.services.execution import MediaOperation, build_copy_request, probe_file
from app.services.process_utils import ProcessControl

MANIFEST = """<?xml version="1.0" encoding="UTF-8"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT2S"
     minBufferTime="PT1S" profiles="urn:mpeg:dash:profile:isoff-on-demand:2011">
<Period start="PT0S">
  <AdaptationSet contentType="video" mimeType="video/mp4" codecs="avc1.42c01e" width="320" height="180">
    <Representation id="v1" bandwidth="128000"><BaseURL>picture.mp4</BaseURL></Representation>
  </AdaptationSet>
  <AdaptationSet contentType="audio" mimeType="audio/mp4" codecs="mp4a.40.2">
    <Representation id="a1" bandwidth="96000"><BaseURL>sound.m4a</BaseURL></Representation>
  </AdaptationSet>
  <AdaptationSet contentType="text" mimeType="text/vtt" lang="ja">
    <Representation id="s1" bandwidth="256"><BaseURL>track.vtt</BaseURL></Representation>
  </AdaptationSet>
</Period>
</MPD>"""


class LocalFiles(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture()
def live_tools():
    downloader = os.getenv("YTDLP_TEST_EXE")
    ffmpeg = os.getenv("FFMPEG_TEST_EXE")
    if not downloader or not ffmpeg:
        pytest.skip("Set YTDLP_TEST_EXE and FFMPEG_TEST_EXE to enable local media integration.")
    cfg = AppConfig(ytdlp_path=downloader, ffmpeg_path=ffmpeg)
    tools = Tools.resolve(cfg)
    assert tools.ffmpeg and tools.ytdlp and tools.ffprobe
    return tools


@pytest.fixture()
def dash_source(live_tools: Tools, tmp_path: Path, monkeypatch):
    """Serve separate H.264, silent AAC and Japanese WebVTT on localhost."""
    tools = live_tools
    control = ProcessControl()
    source = tmp_path / "source"
    source.mkdir()
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    # Independent files let yt-dlp download two formats using the normal extractor.
    control.run(
        [
            tools.ffmpeg,
            "-v",
            "error",
            "-nostdin",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=12",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo",
            "-t",
            "2",
            "-map",
            "0:v",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            str(source / "picture.mp4"),
            "-t",
            "2",
            "-map",
            "1:a",
            "-c:a",
            "aac",
            str(source / "sound.m4a"),
        ],
        timeout=30,
    )
    (source / "track.vtt").write_text(
        "WEBVTT\n\n00:00:00.100 --> 00:00:01.900\n日本語\nTest cue\n\n", encoding="utf-8"
    )
    (source / "sample.mpd").write_text(MANIFEST, encoding="utf-8")
    handler = functools.partial(LocalFiles, directory=str(source))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield source, f"http://127.0.0.1:{server.server_port}/sample.mpd"
        finally:
            server.shutdown()
            thread.join(2)


def test_empty_subtitle_cannot_report_success(live_tools: Tools, tmp_path: Path, dash_source):
    source, url = dash_source
    (source / "sample.mpd").write_text(
        MANIFEST.replace("text/vtt", "application/x-subrip").replace("track.vtt", "track.srt"),
        encoding="utf-8",
    )
    (source / "track.srt").write_text("1\n00:00:00,500 --> 00:00:01,500\n\n", encoding="utf-8")
    dest = tmp_path / "Downloads"
    opts = DownloadOptions(str(dest), mode="subtitle")
    req = plan_download(AppConfig(use_temp_dir=False), opts, url)
    result = MediaOperation(req, live_tools, ProcessControl(), lambda _: None, lambda _: None).run()
    assert result.state == JobState.FAILED and "subtitle" in result.message
    assert not result.files and not list(dest.glob("*.srt"))


def test_language_exclusion_and_clipped_subtitles_only(live_tools: Tools, tmp_path: Path, dash_source):
    source, url = dash_source
    english = """  <AdaptationSet contentType="text" mimeType="text/vtt" lang="en">
    <Representation id="s2" bandwidth="256"><BaseURL>eng.vtt</BaseURL></Representation>
  </AdaptationSet>
"""
    (source / "sample.mpd").write_text(
        MANIFEST.replace(
            '  <AdaptationSet contentType="text"', english + '  <AdaptationSet contentType="text"'
        ),
        encoding="utf-8",
    )
    (source / "eng.vtt").write_text(
        "WEBVTT\n\n00:00:00.100 --> 00:00:01.900\nEnglish test\n\n", encoding="utf-8"
    )
    dest = tmp_path / "Downloads"
    opts = DownloadOptions(
        str(dest), mode="subtitle", name="A.B", language="all,-en", clip=True, start="0.2", end="1.2"
    )
    req = plan_download(AppConfig(use_temp_dir=False), opts, url)
    result = MediaOperation(req, live_tools, ProcessControl(), lambda _: None, lambda _: None).run()
    assert result.state == JobState.DONE, result
    subtitle = dest / "A.B.ja.srt"
    assert result.files == (str(subtitle),) and set(dest.iterdir()) == {subtitle}
    text = subtitle.read_text(encoding="utf-8-sig")
    assert "日本語" in text and "00:00:00,000 --> 00:00:01,000" in text


@pytest.mark.parametrize("captions,suffix", [("separate", ".srt"), ("external", ".vtt")])
def test_separate_subtitles_on_source_without_sponsor_segments(
    live_tools: Tools, tmp_path: Path, dash_source, captions, suffix
):
    _, url = dash_source
    dest = tmp_path / "Downloads"
    cfg = AppConfig(use_temp_dir=False, sponsorblock_remove=True, embed_metadata=True)
    opts = DownloadOptions(str(dest), captions=captions, language="all,-live_chat", container="mp4")
    req = plan_download(cfg, opts, url)
    messages = []
    result = MediaOperation(req, live_tools, ProcessControl(), lambda _: None, messages.append).run()
    assert result.state == JobState.DONE, result
    video, subtitle = map(Path, result.files)
    assert video.suffix == ".mp4" and subtitle.name == video.stem + ".ja" + suffix
    assert "日本語" in subtitle.read_text(encoding="utf-8")
    assert "Cutting sponsors" not in messages
    assert set(dest.iterdir()) == {video, subtitle}


def test_local_dash_download_and_windows_copy(live_tools: Tools, tmp_path: Path, dash_source):
    """Hash packets after both remuxes."""
    tools = live_tools
    control = ProcessControl()
    source, url = dash_source
    dest = tmp_path / "Downloads"

    def packet_hash(path: Path, kind: str):
        # Map just one stream. FFmpeg's streamhash report can also include the
        # container time base, which legitimately changes when remuxing to MKV.
        return control.run(
            [
                tools.ffmpeg,
                "-v",
                "error",
                "-i",
                str(path),
                "-map",
                "0:" + kind + ":0",
                "-c",
                "copy",
                "-f",
                "hash",
                "-hash",
                "sha256",
                "-",
            ],
            timeout=15,
        ).strip()

    def execute(request):
        result = MediaOperation(request, tools, control, lambda _: None, lambda _: None).run()
        assert result.state == JobState.DONE, result
        return [Path(path) for path in result.files]

    raw = control.run(build_analyze_command(tools.ytdlp, url), timeout=40)
    info = parse_video_info(url, json.loads(raw))
    options = DownloadOptions(str(dest), name="Sample 100%", sidecar=True, language="ja")
    req = plan_download(AppConfig(use_temp_dir=False), options, url, info)
    assert req.separate_inputs
    video, srt = execute(req)

    assert video.name == "Sample 100%.mkv" and srt.name == "Sample 100%.ja.srt"
    assert "日本語" in srt.read_text(encoding="utf-8")
    tracks = text_tracks(probe_file(tools.ffprobe, video, control))
    assert [(track.language, track.codec) for track in tracks] == [("jpn", "subrip")]
    # Simulate a pre-v2 download with a WebVTT track and no nearby sidecar.
    old = source / "existing.mkv"
    control.run(
        [
            tools.ffmpeg,
            "-v",
            "error",
            "-i",
            str(video),
            "-map",
            "0",
            "-c",
            "copy",
            "-c:s",
            "webvtt",
            str(old),
        ],
        timeout=15,
    )
    original = hashlib.sha256(old.read_bytes()).digest()
    stream = text_tracks(probe_file(tools.ffprobe, old, control))[0]
    assert stream.codec == "webvtt"
    (copy,) = execute(build_copy_request(old, dest, stream.index, stream.language))
    assert copy.name == "existing.windows.mkv"
    assert hashlib.sha256(old.read_bytes()).digest() == original
    for path in [video, copy]:
        assert text_tracks(probe_file(tools.ffprobe, path, control))[0].codec == "subrip"
        assert "日本語" in control.run(
            [tools.ffmpeg, "-v", "error", "-i", str(path), "-map", "0:s:0", "-f", "srt", "-"],
            timeout=15,
        )
        assert packet_hash(path, "v") == packet_hash(source / "picture.mp4", "v")
        assert packet_hash(path, "a") == packet_hash(source / "sound.m4a", "a")
    assert set(dest.iterdir()) == {video, srt, copy}
