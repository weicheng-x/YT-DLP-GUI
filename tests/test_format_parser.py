"""Tests for yt-dlp JSON metadata and TVer HLS format parsing."""

from __future__ import annotations

from app.core.format_parser import parse_video_info


def test_parse_tver_hls_audio_with_null_acodec() -> None:
    payload = {
        "id": "eps5ywfigm",
        "title": "Sample TVer Show",
        "description": "Line 1\nLine 2",
        "duration": 2700,
        "thumbnails": [
            {"url": "https://img/small.jpg", "width": 320, "height": 180},
            {"url": "https://img/large.jpg", "width": 1280, "height": 720},
        ],
        "formats": [
            {
                "format_id": "hls-ts_AUDIO-1_1-pro_abc",
                "format_note": "pro_abc, low",
                "ext": "mp4",
                "vcodec": "none",
                "acodec": None,
                "audio_ext": "mp4",
                "video_ext": "none",
                "resolution": "audio only",
                "language": "und",
            },
            {
                "format_id": "hls-ts_AUDIO-0_2-pro_abc",
                "format_note": "pro_abc, high",
                "ext": "mp4",
                "vcodec": "none",
                "acodec": None,
                "audio_ext": "mp4",
                "video_ext": "none",
                "resolution": "audio only",
                "language": "und",
            },
            {
                "format_id": "hls-3401-1",
                "ext": "mp4",
                "width": 1920,
                "height": 1080,
                "fps": 29.97,
                "vcodec": "avc1.640028",
                "acodec": "none",
                "video_ext": "mp4",
                "audio_ext": "none",
                "vbr": 3401.25,
            },
        ],
        "subtitles": {
            "live_chat": [{"ext": "json"}],
            "ja": [{"ext": "vtt", "url": "https://tracks/ja.vtt"}],
        },
        "automatic_captions": {
            "en": [{"ext": "vtt", "name": "English"}],
        },
    }

    info = parse_video_info("https://tver.jp/episodes/eps5ywfigm", payload)
    assert info.title == "Sample TVer Show"
    assert info.thumbnail_url == "https://img/large.jpg"
    assert len(info.video_formats) == 1
    assert info.video_formats[0].format_id == "hls-3401-1"
    assert len(info.audio_formats) == 2
    # Non-low audio format should sort first
    assert info.audio_formats[0].format_id == "hls-ts_AUDIO-0_2-pro_abc"
    assert "low" not in info.audio_formats[0].display_label().lower()
    # live_chat excluded, manual sub before auto caption
    assert [s.lang for s in info.subtitles] == ["ja", "en"]
    assert info.subtitles[0].is_auto is False
    assert info.subtitles[1].is_auto is True


def test_parse_playlist_unwraps_first_entry() -> None:
    payload = {
        "_type": "playlist",
        "entries": [
            {"id": "1", "title": "First Entry", "formats": []},
            {"id": "2", "title": "Second Entry", "formats": []},
        ],
    }
    info = parse_video_info("https://example.com/list", payload)
    assert info.title == "First Entry" and info.media_id == "1"


def test_preview_keeps_the_id_and_available_tracks_without_raw_media_links() -> None:
    from app.config import AppConfig
    from app.core.planner import DownloadOptions
    from app.core.preview import preview

    signed = "https://cdn.example.com/item?token=temporary"
    data = {
        "id": "123",
        "url": signed,
        "title": "Episode",
        "subtitles": {"en": [], "ja": [{"ext": "vtt", "url": signed}], "de": [None, {}]},
        "automatic_captions": {"ja": [{"ext": "vtt", "url": signed}]},
    }
    info = parse_video_info("https://example.org/watch", data)
    assert info.has_direct_url and signed not in repr(info)
    assert [(s.lang, s.is_auto) for s in info.subtitles] == [("ja", False), ("ja", True)]
    assert preview(DownloadOptions("Downloads"), AppConfig(), info).filename == "Episode [123].mkv"
