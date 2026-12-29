"""Tests for progress template parsing, HLS fragments, aria2c, and destinations."""

from __future__ import annotations

from app.core.progress_parser import (
    apply_aria2_line,
    apply_progress_payload,
    detect_destination_path,
    detect_postprocess_status,
    detect_stream_stage,
)
from app.models import ProgressInfo


def test_apply_progress_payload_standard_bytes() -> None:
    p = ProgressInfo()
    apply_progress_payload("5242880|10485760|NA|1048576| 50.0%|downloading|0|0", p)
    assert p.downloaded_bytes == 5242880
    assert p.total_bytes == 10485760
    assert p.speed_bytes == 1048576
    assert p.percent == 50.0
    assert p.status == "Downloading (50.0%)"


def test_apply_progress_payload_hls_fragments_without_total_bytes() -> None:
    p = ProgressInfo()
    apply_progress_payload("2048000|NA|NA|512000|  NA%|downloading|25|100", p)
    assert p.downloaded_bytes == 2048000
    assert p.total_bytes == 0.0
    assert p.fragment_index == 25
    assert p.fragment_count == 100
    assert p.percent == 25.0
    assert p.status == "Downloading (frag 25/100, 25.0%)"


def test_apply_aria2_line_and_stage_detection() -> None:
    p = ProgressInfo(downloader="aria2c")
    matched = apply_aria2_line("[#abc123 12MiB/40MiB(30%) CN:16 DL:4.5MiB ETA:6s]", p)
    assert matched is True
    assert p.percent == 30.0
    assert p.total_bytes == 40 * 1024 * 1024

    assert (
        detect_postprocess_status('[EmbedSubtitle] Embedding subtitles in "x.mp4"')
        == "Embedding subtitles..."
    )
    assert detect_postprocess_status('[Merger] Merging formats into "x.mkv"') == "Merging..."
    assert (
        detect_destination_path('[Merger] Merging formats into "D:\\out\\video.mkv"')
        == r"D:\out\video.mkv"
    )
    assert detect_destination_path(r"[download] Destination: D:\out\sub.ja.vtt") == r"D:\out\sub.ja.vtt"


def test_detect_stream_stage_and_stage_progress_label() -> None:
    assert detect_stream_stage(r"D:\out\video.f137.mp4", completed_streams=0) == "Video"
    assert detect_stream_stage(r"D:\out\video.f140.m4a", completed_streams=1) == "Audio"
    assert detect_stream_stage(r"D:\out\video.ja.vtt", completed_streams=2) == "Subtitles"
    assert detect_stream_stage(r"D:\out\video.f251.webm", completed_streams=1) == "Stream 2"

    p = ProgressInfo(stream_stage="Audio")
    apply_progress_payload("1048576|2097152|NA|524288| 50.0%|downloading|0|0", p)
    assert p.status == "Downloading Audio (50.0%)"


def test_postprocess_stages_and_movefiles_destination() -> None:
    assert detect_postprocess_status("[SponsorBlock] Fetching segments") == "Fetching SponsorBlock..."
    assert detect_postprocess_status("[ModifyChapters] Removing chapters") == "Cutting sponsors..."
    assert detect_postprocess_status("[SponsorBlock] SponsorBlock is not supported for TVer") is None
    assert detect_postprocess_status("[ModifyChapters] SponsorBlock information is unavailable") is None
    assert detect_postprocess_status("[VideoRemuxer] Remuxing video") == "Remuxing..."
    assert detect_postprocess_status("[Metadata] Adding metadata") == "Embedding metadata..."
    assert detect_postprocess_status("[EmbedThumbnail] AtomicParsley") == "Embedding thumbnail..."
    assert detect_postprocess_status('[MoveFiles] Moving file "a" to "b"') == "Moving to folder..."
    assert (
        detect_destination_path(
            r'[MoveFiles] Moving file "E:\yt-dlp-temp\video.mp4" to "D:\Downloads\video.mp4"'
        )
        == r"D:\Downloads\video.mp4"
    )
