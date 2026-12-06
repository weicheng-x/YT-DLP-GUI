"""Tests for Playwright stream URL/MIME matching and cookie header formatting."""

from __future__ import annotations

from app.core.stream_matcher import (
    format_cookie_header,
    is_stream_response,
    is_stream_url,
)


def test_is_stream_url_matches_manifests_and_mp4_and_ignores_segments() -> None:
    assert is_stream_url("https://cdn.example.com/hls/master.m3u8?token=abc") is True
    assert is_stream_url("https://cdn.example.com/dash/manifest.mpd") is True
    assert is_stream_url("https://cdn.example.com/media/video.mp4") is True
    assert is_stream_url("https://cdn.example.com/proxy?url=stream.m3u8") is True

    # Segments & non-http URLs must be ignored
    assert is_stream_url("https://cdn.example.com/hls/seg_001.ts") is False
    assert is_stream_url("https://cdn.example.com/dash/chunk_01.m4s") is False
    assert is_stream_url("https://cdn.example.com/subs/ja.vtt") is False
    assert is_stream_url("blob:https://example.com/1234") is False
    assert is_stream_url("") is False


def test_is_stream_response_checks_mime_and_min_mp4_size() -> None:
    assert is_stream_response("https://cdn.example.com/manifest", "application/vnd.apple.mpegurl") is True
    assert is_stream_response("https://cdn.example.com/stream", "application/dash+xml; charset=utf-8") is True
    assert is_stream_response("https://cdn.example.com/clip", "video/mp4", content_length=250_000) is True
    # Tiny mp4 tracking pixel/preview should be rejected
    assert is_stream_response("https://cdn.example.com/pixel.mp4", "video/mp4", content_length=12_000) is False
    assert is_stream_response("https://cdn.example.com/page.html", "text/html") is False


def test_format_cookie_header() -> None:
    cookies = [
        {"name": "sid", "value": "abc123"},
        {"name": "cf_clearance", "value": "xyz"},
        {"name": "", "value": "ignored"},
    ]
    assert format_cookie_header(cookies) == "sid=abc123; cf_clearance=xyz"
