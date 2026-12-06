"""Unit tests for native Firefox stream sniffer bridge and payload parsing."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from app.core.stream_matcher import parse_captured_stream_payload
from app.services.stream_sniffer import StreamCaptureServer, find_firefox_executable


def test_parse_captured_stream_payload_valid_and_invalid() -> None:
    stream = parse_captured_stream_payload(
        {
            "stream_url": "https://cdn.example.com/hls/master.m3u8?token=abc",
            "page_url": "https://video.example.com/watch/1",
            "page_title": "Episode 1",
            "user_agent": "Mozilla/5.0 Firefox/128.0",
            "referer": "https://video.example.com/",
            "cookie": "sid=123",
            "content_type": "application/vnd.apple.mpegurl",
        }
    )
    assert stream is not None
    assert stream.stream_url == "https://cdn.example.com/hls/master.m3u8?token=abc"
    assert stream.page_title == "Episode 1"
    assert stream.referer == "https://video.example.com/"
    assert stream.cookie == "sid=123"

    # Ignored segment and tiny MP4 must be rejected
    assert (
        parse_captured_stream_payload({"stream_url": "https://cdn.example.com/seg_01.ts"}) is None
    )
    assert (
        parse_captured_stream_payload(
            {
                "stream_url": "https://cdn.example.com/tiny.mp4",
                "content_type": "video/mp4",
                "content_length": 1024,
            }
        )
        is None
    )
    assert parse_captured_stream_payload({"stream_url": ""}) is None


def test_stream_capture_server_status_capture_and_dedup() -> None:
    server = StreamCaptureServer(target_url="https://video.example.com/watch/1", port=0)
    server.start()
    try:
        base = f"http://127.0.0.1:{server.bound_port}"

        with urllib.request.urlopen(f"{base}/status", timeout=3) as resp:
            status_data = json.loads(resp.read().decode("utf-8"))
        assert status_data["listening"] is True
        assert status_data["target_url"] == "https://video.example.com/watch/1"

        payload = json.dumps(
            {
                "stream_url": "https://cdn.example.com/live/index.m3u8",
                "page_title": "Sample Video",
                "user_agent": "Firefox",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{base}/capture",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            first = json.loads(resp.read().decode("utf-8"))
        assert first == {"ok": True, "close_tab": True}
        assert server.captured_event.is_set()
        assert server.captured_stream is not None
        assert server.captured_stream.stream_url == "https://cdn.example.com/live/index.m3u8"

        # Second capture should not close another tab
        req2 = urllib.request.Request(
            f"{base}/capture",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req2, timeout=3) as resp:
            second = json.loads(resp.read().decode("utf-8"))
        assert second == {"ok": False, "close_tab": False}

        # Malformed JSON returns 400
        bad_req = urllib.request.Request(
            f"{base}/capture",
            data=b"{bad json",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(bad_req, timeout=3)
        assert exc_info.value.code == 400
    finally:
        server.stop()


def test_find_firefox_executable_uses_which(monkeypatch, tmp_path: Path) -> None:
    fake_exe = tmp_path / "firefox.exe"
    fake_exe.write_text("", encoding="utf-8")
    monkeypatch.setattr("shutil.which", lambda name: str(fake_exe) if "firefox" in name else None)
    assert find_firefox_executable() == str(fake_exe)
