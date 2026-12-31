"""User-facing predictions for filenames and selected tracks."""

from __future__ import annotations

from dataclasses import dataclass

from app.config import AppConfig
from app.constants import DEFAULT_FILENAME_TEMPLATE
from app.core.planner import (
    LANGUAGES,
    DownloadOptions,
    matching_subtitles,
    select_tracks,
)
from app.core.validation import sanitize_filename
from app.models import VideoInfo, clean_codec


@dataclass(frozen=True)
class Preview:
    filename: str
    detail: str
    sidecar: str = ""
    note: str = ""


def preview(
    opts: DownloadOptions, cfg: AppConfig, info: VideoInfo | None, batch: bool = False
) -> Preview:
    stem = opts.name
    if not stem and info:
        stem = info.title
        if cfg.filename_template == DEFAULT_FILENAME_TEMPLATE and info.media_id:
            stem += f" [{info.media_id}]"
        elif cfg.filename_template not in ("", DEFAULT_FILENAME_TEMPLATE, "%(title)s"):
            stem = "Name from template"
    if not stem:
        stem = "Each video" if batch else "Video title"
    stem = sanitize_filename(stem)
    ext = opts.output_format
    parts = []
    video = audio = None
    names = {code: name for name, code in LANGUAGES}
    audio_language = ""
    if info and not opts.allow_format:
        try:
            video, audio = select_tracks(opts, info)
        except ValueError:
            # The editor displays the validation error. Avoid predicting a different track.
            video = audio = None
    if opts.mode in ("combined", "video"):
        if opts.allow_format:
            parts.append("Custom format")
        elif video and video.height:
            parts.append(f"{video.height}p")
        else:
            parts.append("Best available" if opts.quality == "best" else f"Up to {opts.quality}p")
        if opts.mode == "video":
            parts.append("Silent")
    if opts.mode in ("combined", "audio") and not opts.allow_format:
        codec = ""
        if video and video.has_audio and not opts.audio_id and opts.mode == "combined":
            codec = video.acodec
        elif audio:
            codec = audio.acodec
            if audio.language:
                audio_language = audio.language
                parts.append(names.get(audio.language, audio.language.upper()) + " audio")
        if codec:
            parts.append(clean_codec(codec).upper())
        elif opts.mode == "audio":
            parts.append("Audio only")
    tracks = [opts.subtitle] if opts.subtitle else []
    if info and not tracks and opts.captions != "off":
        tracks = matching_subtitles(info.subtitles, opts.language, opts.include_auto)
    track = tracks[0] if tracks else None
    language = track.lang if track else "language"
    if opts.captions in ("external", "separate") or (
        opts.sidecar and opts.captions in ("windows", "original")
    ):
        suffix = "srt"
        if opts.captions in ("external", "original"):
            suffix = track.ext if track and track.ext else "source"
        extra = f"{stem}.{sanitize_filename(language)}.{suffix}"
        if len(tracks) > 1:
            extra += f"  + {len(tracks) - 1} more"
    else:
        extra = ""
    note = ""
    if opts.captions != "off":
        if info and not tracks:
            note = "No matching captions. Choose a different language or save without them."
            extra = ""
        elif len(tracks) > 1:
            kind = {
                "windows": "SRT tracks inside",
                "original": "source tracks inside",
                "separate": "SRT files",
                "external": "subtitle files",
            }.get(opts.captions, "subtitle tracks")
            parts.append(f"{len(tracks)} {kind}")
        elif opts.captions == "windows":
            selected = (
                (track.name or names.get(language, language.upper())) + " "
                if track and language != audio_language
                else ""
            )
            parts.append(selected + ("SRT inside" if track or info else "SRT if available"))
        elif opts.captions == "burn":
            parts.append("Permanent captions")
        elif opts.captions == "original":
            parts.append("Source captions")
        elif opts.mode == "subtitle":
            parts.append("Separate SRT")
    if opts.clip:
        parts.append(f"{opts.start or '0'} – {opts.end or 'end'}")
    if opts.mode == "subtitle":
        return Preview(extra or stem + ".srt", " · ".join(parts), "", note)
    if extra and opts.mode == "combined" and cfg.sponsorblock_remove and not cfg.fast_postprocess:
        note = "Separate subtitles may lose sync after SponsorBlock cuts."
    if ext == "auto":
        parts.append("Automatic format")
    return Preview(stem + ("." + ext if ext != "auto" else ""), " · ".join(parts), extra, note)
