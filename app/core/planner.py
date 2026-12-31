"""Turn editor choices into an immutable plan. No widgets or disk access here."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from app.config import AppConfig
from app.constants import ALL_SUBTITLE_LANGS, CONTAINERS, DEFAULT_FILENAME_TEMPLATE
from app.core.arguments import review_arguments
from app.core.validation import (
    clip_seconds,
    sanitize_filename,
    validate_proxy_url,
    validate_rate_limit,
    validate_url,
)
from app.models import (
    AudioFormat,
    CapturedStream,
    DownloadRequest,
    SubtitleFormat,
    VideoFormat,
    VideoInfo,
)

MODES = (
    ("Video + audio", "combined"),
    ("Audio only", "audio"),
    ("Video only · silent", "video"),
    ("Subtitles only", "subtitle"),
)
CAPTIONS = (
    ("Windows captions", "windows"),
    ("Keep original track", "original"),
    ("Separate SRT file", "separate"),
    ("Separate source file", "external"),
    ("Always visible", "burn"),
    ("Off", "off"),
)
LANGUAGES = (
    ("Automatic", "auto"),
    ("English", "en"),
    ("Japanese", "ja"),
    ("Spanish", "es"),
    ("Chinese", "zh.*"),
    ("Korean", "ko"),
    ("French", "fr"),
    ("German", "de"),
    ("All manual tracks", ALL_SUBTITLE_LANGS),
)
QUALITY = (
    ("Best available", "best"),
    ("Up to 1080p", "1080"),
    ("Up to 720p", "720"),
    ("Up to 480p", "480"),
)
POLICIES = (("Keep both", "keep"), ("Skip existing", "skip"), ("Ask before replacing", "ask"))


@dataclass(frozen=True)
class DownloadOptions:
    folder: str
    name: str = ""
    mode: str = "combined"
    quality: str = "best"
    audio_quality: str = "best"
    captions: str = "windows"
    language: str = "auto"
    sidecar: bool = False
    include_auto: bool = False
    container: str = "mkv"
    video_id: str = ""
    audio_id: str = ""
    subtitle: SubtitleFormat | None = None
    thumbnail: bool = False
    rate: str = ""
    clip: bool = False
    start: str = ""
    end: str = ""
    force_keyframes: bool = False
    extra: str = ""
    allow_format: bool = False
    collision: str = "keep"

    @property
    def output_format(self) -> str:
        if self.mode == "audio":
            return "auto"
        if self.mode == "subtitle":
            return "srt"
        return "mkv" if self.captions == "windows" else self.container


@dataclass(frozen=True)
class Tools:
    ytdlp: str
    ffmpeg: str = ""
    ffprobe: str = ""
    aria2c: str = ""

    @classmethod
    def resolve(cls, cfg: AppConfig) -> Tools:
        return cls(
            cfg.resolved_ytdlp(), cfg.resolved_ffmpeg(), cfg.resolved_ffprobe(), cfg.resolved_aria2c()
        )

    def check(self, req: DownloadRequest) -> None:
        if req.mode != "copy" and not self.ytdlp:
            raise ValueError("Choose or install yt-dlp in Settings → Tools.")
        if not self.ffmpeg and (req.target_mode != "subtitle" or req.captions == "separate"):
            raise ValueError("Choose FFmpeg in Settings → Tools to process this download.")
        if not self.ffprobe and (
            req.custom_mux or req.captions == "windows" or req.target_mode in ("audio", "subtitle")
        ):
            raise ValueError("FFprobe is needed to check this output. Put it beside FFmpeg or on PATH.")


def _language_patterns(language: str) -> list[tuple[bool, re.Pattern[str]]]:
    patterns = []
    for token in language.split(","):
        token = token.strip()
        pattern = token.removeprefix("-")
        try:
            matcher = re.compile(".*" if pattern == "all" else pattern, re.IGNORECASE)
        except (re.error, OverflowError, RecursionError) as exc:
            raise ValueError("Check the subtitle language or language pattern.") from exc
        patterns.append((token.startswith("-"), matcher))
    return patterns


def matching_subtitles(
    tracks: list[SubtitleFormat], language: str, include_auto: bool = False
) -> list[SubtitleFormat]:
    """Return one track per selected language, preferring manual text."""
    language = language.strip() or "auto"
    available = [s for s in tracks if not s.is_auto or include_auto]
    if language == "auto":
        best = min(
            available,
            key=lambda s: (s.is_auto, s.lang != "en", not s.lang.startswith("en")),
            default=None,
        )
        return [best] if best else []
    try:
        patterns = _language_patterns(language)
    except ValueError:
        # The planner reports incomplete patterns while the user is typing.
        return []
    # yt-dlp evaluates selectors in order. A later token can remove or
    # re-add an earlier match, so returning the first hit is premature.
    matches: dict[str, SubtitleFormat] = {}
    for exclude, pattern in patterns:
        for track in available:
            if pattern.fullmatch(track.lang):
                if exclude:
                    matches.pop(track.lang, None)
                elif track.lang not in matches or not track.is_auto:
                    matches[track.lang] = track
    return list(matches.values())


def select_tracks(
    opts: DownloadOptions, info: VideoInfo | None
) -> tuple[VideoFormat | None, AudioFormat | None]:
    if info is None or opts.mode == "subtitle":
        return None, None
    height = 0 if opts.quality == "best" else int(opts.quality)
    vs = [v for v in info.video_formats if not height or (v.height and v.height <= height)]
    audios = [
        a for a in info.audio_formats if opts.audio_quality != "medium" or (a.abr and a.abr <= 128)
    ]
    video = next((v for v in vs if not opts.video_id or v.format_id == opts.video_id), None)
    audio = next((a for a in audios if not opts.audio_id or a.format_id == opts.audio_id), None)
    if opts.mode != "audio" and info.video_formats and not vs and height:
        raise ValueError("No video track meets this quality limit. Choose a higher limit.")
    if opts.mode != "audio" and not info.video_formats and info.audio_formats:
        raise ValueError("This source has audio only. Choose Audio only.")
    if opts.video_id and not video or opts.audio_id and not audio:
        raise ValueError(
            "The selected track is unavailable at this quality. Choose Automatic or another quality."
        )
    if opts.mode == "audio":
        return None, audio
    if opts.mode == "video":
        return video, None
    if video and video.has_audio:
        if not opts.audio_id:
            return video, None
        video_only = next((v for v in vs if not v.has_audio), None)
        if not video_only or opts.video_id:
            raise ValueError(
                "This video already includes audio. Choose a video-only track or Automatic audio."
            )
        video = video_only
    if video and not audio and not opts.video_id:
        # Prefer an actual combined stream to an incomplete video-only result.
        video = next((v for v in vs if v.has_audio), video)
    if video and not video.has_audio and not audio and info.audio_formats:
        raise ValueError("No matching audio track. Choose a different audio quality.")
    return video, audio


def _validate_clip(opts: DownloadOptions, info: VideoInfo | None) -> None:
    if not opts.clip:
        return
    if not (opts.start or opts.end):
        raise ValueError("Enter the start or end of the clip.")
    start = clip_seconds(opts.start)
    end = clip_seconds(opts.end or "inf")
    if start >= end:
        raise ValueError("The end of the clip must come after the start.")
    if (
        info
        and info.duration
        and (start >= info.duration or (end != float("inf") and end > info.duration + 0.5))
    ):
        raise ValueError("Choose a time inside the video.")


def plan_download(
    cfg: AppConfig,
    opts: DownloadOptions,
    page: str,
    info: VideoInfo | None = None,
    captured: CapturedStream | None = None,
) -> DownloadRequest:
    page = validate_url(page)
    url = validate_url(captured.stream_url) if captured else page
    if info is not None and info.url != url:
        raise ValueError("The link changed. Analyze it again.")
    if captured and captured.page_url != page:
        raise ValueError("The Firefox session belongs to a different link. Capture this page again.")
    if not opts.folder.strip():
        raise ValueError("Choose a destination folder.")
    if opts.mode not in dict(MODES).values() or opts.quality not in dict(QUALITY).values():
        raise ValueError("Choose a valid download type and quality.")
    if opts.audio_quality not in ("best", "medium"):
        raise ValueError("Choose a valid audio quality.")
    if opts.collision not in dict(POLICIES).values():
        raise ValueError("Choose what to do with existing files.")
    mode = opts.mode
    sub = "off" if mode == "audio" else "separate" if mode == "subtitle" else opts.captions
    if sub not in dict(CAPTIONS).values():
        raise ValueError("Choose a subtitle option.")
    fmt = opts.output_format
    if mode != "subtitle" and fmt not in CONTAINERS:
        raise ValueError("Choose a supported container.")
    review = review_arguments(
        opts.extra,
        container=fmt,
        rate=opts.rate,
        captured=bool(captured),
        mode=mode,
        allow_format=opts.allow_format,
    )
    if review.conflict:
        raise ValueError(review.conflict)
    if "--recode-video" in review.tokens and sub in ("windows", "burn"):
        raise ValueError("Remove custom recoding or choose another subtitle option.")
    _validate_clip(opts, info)
    rate = validate_rate_limit(review.rate or opts.rate)
    proxy = validate_proxy_url(cfg.proxy)
    track = opts.subtitle if sub != "off" else None
    if track and info and track not in info.subtitles:
        raise ValueError("Select a subtitle track for the current link.")
    if mode == "subtitle" and info and not info.subtitles:
        raise ValueError("No subtitles were found for this video.")
    language = opts.language.strip() or "auto"
    if sub != "off" and not track and language != "auto":
        _language_patterns(language)
    if not track and (mode == "subtitle" or sub == "burn"):
        matches = matching_subtitles(info.subtitles, language, opts.include_auto) if info else []
        if sub == "burn" and (language == "all" or "," in language or len(matches) > 1):
            raise ValueError("Choose one subtitle language for always visible captions.")
        if info and not matches:
            if sub == "burn":
                raise ValueError("Choose an available subtitle track to burn into the video.")
            raise ValueError("Choose a matching subtitle language or an available automatic track.")
    embed_metadata = cfg.embed_metadata and not captured
    if mode == "combined" and not cfg.fast_postprocess:
        if (cfg.split_chapters or cfg.sponsorblock_remove) and (sub == "burn" or opts.clip):
            raise ValueError(
                "Disable chapter splitting and sponsor cuts in Settings for clips or permanent captions."
            )
        if cfg.embed_thumbnail and (sub == "burn" or opts.clip):
            raise ValueError(
                "Disable embedded cover art for clips or permanent captions. You can still save a thumbnail."
            )
        if (
            (cfg.split_chapters or cfg.embed_thumbnail or embed_metadata)
            and opts.sidecar
            and track
            and track.is_auto
            and sub in ("windows", "original")
        ):
            raise ValueError(
                "To save this automatic track twice, disable optional processing in Settings."
            )
    if opts.clip and sub == "original":
        raise ValueError("Use Windows captions, Separate SRT or Off for clips to keep timing in sync.")
    if opts.clip and sub == "external":
        raise ValueError("Choose Separate SRT for a timed clip.")
    if cfg.cookie_mode == "file" and not cfg.cookie_file and not captured and not cfg.mimic_firefox:
        raise ValueError("Select a cookies file or turn off cookie import in Settings.")
    video, audio = (None, None) if review.format_override else select_tracks(opts, info)
    vid = video.format_id if video else None
    aid = audio.format_id if audio else None
    if mode == "combined" and not video and not opts.audio_id:
        aid = None
    # For known elementary inputs download both in one yt-dlp invocation,
    # then have FFmpeg do the merge and subtitle work together.
    pair = bool(
        mode == "combined"
        and vid
        and aid
        and sub in ("windows", "burn")
        and not opts.clip
        and not review.tokens
        and not opts.thumbnail
        and (
            cfg.fast_postprocess
            or not (
                embed_metadata
                or cfg.embed_thumbnail
                or cfg.embed_chapters
                or cfg.split_chapters
                or cfg.sponsorblock_remove
            )
        )
    )
    template = cfg.filename_template.strip() or DEFAULT_FILENAME_TEMPLATE
    if any(c in template for c in ("/", "\\", "\x00", "\r", "\n")) or re.match("^[a-zA-Z]+:", template):
        raise ValueError("The filename template must be a filename, without a folder.")
    target = Path(opts.folder)
    if opts.name:
        target /= sanitize_filename(opts.name) + "." + (fmt if fmt != "auto" else "media")
    return DownloadRequest(
        url=url,
        source_page=page if captured else "",
        captured=bool(captured),
        title_hint=opts.name or (info.title if info else ""),
        output_path=str(target),
        target_kind="file" if opts.name else "folder",
        filename_template=template,
        collision=opts.collision,
        mode=mode,
        container_format=fmt,
        quality_preset=opts.quality,
        audio_quality_preset=opts.audio_quality,
        video_format_id=vid,
        audio_format_id=aid,
        subtitle=track,
        caption_mode=sub,
        embed_subtitles=sub in ("original", "windows"),
        keep_external_subtitles=opts.sidecar and sub in ("windows", "original"),
        preferred_sub_langs=language,
        auto_sub_fallback=not track and sub != "off",
        include_auto=opts.include_auto,
        download_thumbnail=opts.thumbnail,
        rate_limit=rate,
        extra_args=opts.extra,
        arguments=review.tokens,
        separate_inputs=pair,
        custom_format=review.format_override,
        cookie_mode="none" if captured or cfg.mimic_firefox else cfg.cookie_mode,
        cookie_browser=cfg.cookie_browser,
        cookie_browser_profile="" if captured else cfg.cookie_browser_profile,
        cookie_file="" if captured else cfg.cookie_file,
        mimic_firefox=cfg.mimic_firefox and not captured,
        custom_referer=captured.referer if captured else "",
        proxy=proxy,
        force_ipv4=cfg.force_ipv4,
        use_aria2c=cfg.use_aria2c,
        aria2c_connections=cfg.aria2c_connections,
        concurrent_fragments=cfg.concurrent_fragments,
        temp_dir=cfg.resolved_temp_dir() if cfg.use_temp_dir else "",
        fast_postprocess=cfg.fast_postprocess,
        embed_thumbnail=cfg.embed_thumbnail,
        embed_metadata=embed_metadata,
        embed_chapters=cfg.embed_chapters,
        split_chapters=cfg.split_chapters,
        sponsorblock_remove=cfg.sponsorblock_remove,
        clip_enabled=opts.clip,
        clip_start=opts.start,
        clip_end=opts.end,
        force_keyframes=opts.force_keyframes,
    )


def describe(req: DownloadRequest) -> str:
    label = {
        "video": "Silent video",
        "audio": "Audio only",
        "combined": "Video + audio",
        "subtitle": "Subtitles only",
        "copy": "Windows copy",
    }[req.target_mode]
    parts = [label]
    if req.target_mode in ("combined", "video"):
        parts.append(
            "Custom quality"
            if req.custom_format
            else ("Best available" if req.quality_preset == "best" else f"Up to {req.quality_preset}p")
        )
        if req.container_format != "auto":
            parts.append(req.container_format.upper())
    if req.captions != "off":
        captions = {
            "original": "Source track",
            "windows": "SRT inside",
            "burn": "Burned in",
            "separate": "SRT file",
            "external": "Subtitle file",
        }[req.captions]
        if req.keep_external_subtitles:
            captions += " + separate file"
        if req.subtitle:
            captions += " (" + req.subtitle.lang + (" · auto" if req.subtitle.is_auto else "") + ")"
        parts.append(captions)
    if req.clip_enabled:
        parts.append((req.clip_start or "0") + " – " + (req.clip_end or "end"))
    return " · ".join(parts)
