"""Pure metadata and stream parser for yt-dlp JSON output."""

from __future__ import annotations

from typing import Any

from app.models import AudioFormat, SubtitleFormat, VideoFormat, VideoInfo

_IMAGE_EXTS = frozenset({"mhtml", "jpg", "jpeg", "png", "webp"})
_PREFERRED_SUB_EXTS = ("vtt", "srt", "ass", "ttml")


def _unwrap_entry(data: dict[str, Any]) -> dict[str, Any]:
    entries = data.get("entries")
    if isinstance(entries, list) and entries:
        first = next((item for item in entries if isinstance(item, dict)), None)
        if first is not None:
            return first
    return data


def _pick_thumbnail(data: dict[str, Any]) -> str:
    direct = data.get("thumbnail")
    if isinstance(direct, str) and direct:
        return direct
    thumbnails = data.get("thumbnails")
    if not isinstance(thumbnails, list):
        return ""
    valid = [t for t in thumbnails if isinstance(t, dict) and t.get("url")]
    if not valid:
        return ""
    valid.sort(key=lambda t: (t.get("width") or 0) * (t.get("height") or 0), reverse=True)
    return str(valid[0]["url"])


def _extract_formats(
    raw_formats: object,
) -> tuple[list[VideoFormat], list[AudioFormat]]:
    video_formats: list[VideoFormat] = []
    audio_formats: list[AudioFormat] = []
    if not isinstance(raw_formats, list):
        return video_formats, audio_formats

    for fmt in raw_formats:
        if not isinstance(fmt, dict):
            continue
        fmt_id = str(fmt.get("format_id") or "")
        ext = str(fmt.get("ext") or "")
        if not fmt_id or ext in _IMAGE_EXTS:
            continue

        raw_vcodec = fmt.get("vcodec")
        raw_acodec = fmt.get("acodec")
        vcodec = "" if raw_vcodec in (None, "none") else str(raw_vcodec)
        acodec = "" if raw_acodec in (None, "none") else str(raw_acodec)
        video_ext = fmt.get("video_ext")
        audio_ext = fmt.get("audio_ext")
        resolution_str = str(fmt.get("resolution") or "").lower()

        has_video = (
            bool(vcodec)
            or (video_ext not in (None, "", "none"))
            or (fmt.get("height") is not None and raw_vcodec != "none")
        )
        has_audio = (
            bool(acodec) or (audio_ext not in (None, "", "none")) or resolution_str == "audio only"
        )
        filesize = fmt.get("filesize") or fmt.get("filesize_approx")

        if has_video:
            video_formats.append(
                VideoFormat(
                    format_id=fmt_id,
                    ext=ext,
                    width=fmt.get("width"),
                    height=fmt.get("height"),
                    fps=fmt.get("fps"),
                    vcodec=vcodec,
                    acodec=acodec,
                    dynamic_range=str(fmt.get("dynamic_range") or "SDR"),
                    vbr=fmt.get("vbr"),
                    tbr=fmt.get("tbr"),
                    filesize=filesize,
                    format_note=str(fmt.get("format_note") or ""),
                    has_audio=has_audio,
                )
            )
        elif has_audio:
            audio_formats.append(
                AudioFormat(
                    format_id=fmt_id,
                    ext=ext,
                    acodec=acodec,
                    abr=fmt.get("abr"),
                    tbr=fmt.get("tbr"),
                    asr=fmt.get("asr"),
                    audio_channels=fmt.get("audio_channels"),
                    language=str(fmt.get("language") or ""),
                    filesize=filesize,
                    format_note=str(fmt.get("format_note") or ""),
                )
            )

    video_formats.sort(
        key=lambda f: (f.height or 0, f.width or 0, f.fps or 0.0, f.vbr or f.tbr or 0.0),
        reverse=True,
    )
    audio_formats.sort(
        key=lambda f: (
            f.abr or f.tbr or 0.0,
            0 if "low" in f.format_note.lower() else 1,
            f.asr or 0,
            f.filesize or 0,
        ),
        reverse=True,
    )
    return video_formats, audio_formats


def _extract_subtitles(source: object, *, is_auto: bool) -> list[SubtitleFormat]:
    """Each yt-dlp dictionary has one entry per language and caption type."""
    tracks: list[SubtitleFormat] = []
    if not isinstance(source, dict):
        return tracks
    for lang, items in source.items():
        if lang == "live_chat" or not isinstance(items, list):
            continue
        formats = [item for item in items if isinstance(item, dict) and item]
        if not formats:
            continue
        preferred = next(
            (item for item in formats if item.get("ext") in _PREFERRED_SUB_EXTS), formats[0]
        )
        tracks.append(
            SubtitleFormat(
                lang=str(lang),
                name=str(preferred.get("name") or ""),
                ext=str(preferred.get("ext") or ""),
                is_auto=is_auto,
            )
        )
    return tracks


def parse_video_info(url: str, data: dict[str, Any]) -> VideoInfo:
    """Convert raw yt-dlp --dump-single-json dictionary into VideoInfo."""
    entry = _unwrap_entry(data)
    video_formats, audio_formats = _extract_formats(entry.get("formats"))

    subtitles = _extract_subtitles(entry.get("subtitles"), is_auto=False)
    subtitles.extend(_extract_subtitles(entry.get("automatic_captions"), is_auto=True))

    return VideoInfo(
        url=url,
        title=str(entry.get("title") or entry.get("fulltitle") or "Untitled"),
        description=str(entry.get("description") or ""),
        duration=entry.get("duration"),
        thumbnail_url=_pick_thumbnail(entry),
        uploader=str(entry.get("uploader") or entry.get("channel") or ""),
        media_id=str(entry.get("id") or ""),
        has_direct_url=bool(entry.get("url")),
        video_formats=video_formats,
        audio_formats=audio_formats,
        subtitles=subtitles,
    )
