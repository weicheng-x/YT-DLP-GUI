"""Pure yt-dlp CLI command construction helpers."""

from __future__ import annotations

from pathlib import Path

from app.constants import (
    DEFAULT_FILENAME_TEMPLATE,
    FIREFOX_IMPERSONATE_TARGET,
    MAX_ARIA2_CONNECTIONS,
    PROGRESS_TEMPLATE,
    RESULT_PREFIX,
)
from app.core.validation import extract_domain_referer, parse_extra_args
from app.models import DownloadRequest


def _format_expr(req: DownloadRequest) -> str:
    """Never relax quality caps or silently substitute another manual format."""
    height = f"[height<={req.quality_preset}]" if req.quality_preset in ("1080", "720", "480") else ""
    bitrate = "[abr<=128]" if req.audio_quality_preset == "medium" else ""
    video = req.video_format_id
    audio = req.audio_format_id
    if req.target_mode == "audio":
        return audio or f"bestaudio{bitrate}/best{bitrate}"
    if req.target_mode == "video":
        return video or f"bestvideo{height}/best{height}"
    if video and audio:
        return video + ("," if req.separate_inputs else "+") + audio
    if video:
        return video
    if audio:
        return f"bestvideo{height}+{audio}"
    return f"bestvideo{height}+bestaudio{bitrate}/best{height}{bitrate}"


def _append_network_auth_args(
    cmd: list[str],
    cookie_mode: str,
    cookie_browser: str,
    cookie_browser_profile: str,
    cookie_file: str,
    proxy: str,
    force_ipv4: bool = False,
    url: str = "",
    mimic_firefox: bool = False,
    custom_referer: str = "",
) -> None:
    if mimic_firefox:
        profile = cookie_browser_profile.strip()
        spec = f"firefox:{profile}" if (cookie_browser == "firefox" and profile) else "firefox"
        cmd.extend(["--cookies-from-browser", spec])
        cmd.extend(["--impersonate", FIREFOX_IMPERSONATE_TARGET])
        referer = custom_referer.strip() or extract_domain_referer(url)
        if referer:
            cmd.extend(["--referer", referer])
    else:
        if cookie_mode == "browser" and cookie_browser:
            profile = cookie_browser_profile.strip()
            spec = f"{cookie_browser}:{profile}" if profile else cookie_browser
            cmd.extend(["--cookies-from-browser", spec])
        elif cookie_mode == "file" and cookie_file.strip():
            cmd.extend(["--cookies", cookie_file.strip()])
        if custom_referer.strip():
            cmd.extend(["--referer", custom_referer.strip()])

    if proxy.strip():
        cmd.extend(["--proxy", proxy.strip()])
    if force_ipv4:
        cmd.append("--force-ipv4")


def build_analyze_command(
    ytdlp_exe: str,
    url: str,
    cookie_mode: str = "none",
    cookie_browser: str = "chrome",
    cookie_browser_profile: str = "",
    cookie_file: str = "",
    proxy: str = "",
    force_ipv4: bool = False,
    extra_args: str = "",
    mimic_firefox: bool = False,
    custom_referer: str = "",
) -> list[str]:
    """Build the yt-dlp command used to extract video metadata JSON."""
    cmd = [
        ytdlp_exe,
        "--ignore-config",
        "--dump-single-json",
        "--playlist-items",
        "1",
        "--no-warnings",
        "--no-playlist",
        "--skip-download",
    ]
    _append_network_auth_args(
        cmd,
        cookie_mode=cookie_mode,
        cookie_browser=cookie_browser,
        cookie_browser_profile=cookie_browser_profile,
        cookie_file=cookie_file,
        proxy=proxy,
        force_ipv4=force_ipv4,
        url=url,
        mimic_firefox=mimic_firefox,
        custom_referer=custom_referer,
    )
    cmd.extend(parse_extra_args(extra_args))
    cmd.extend(["--", url])
    return cmd


def _same_directory(dir_a: str, dir_b: str) -> bool:
    try:
        return Path(dir_a).resolve() == Path(dir_b).resolve()
    except OSError:
        return dir_a.strip().lower() == dir_b.strip().lower()


def _append_output(cmd: list[str], req: DownloadRequest) -> None:
    path = Path(req.output_path)
    home = path if req.is_folder else path.parent
    # A literal, user-supplied stem must not become a yt-dlp template.
    stem = (
        (req.filename_template or DEFAULT_FILENAME_TEMPLATE).strip()
        if req.is_folder
        else path.stem.replace("%", "%%")
    )
    template = stem + (".f%(format_id)s" if req.separate_inputs else "") + ".%(ext)s"
    if req.temp_dir and not _same_directory(str(home), req.temp_dir):
        cmd.extend(["-P", f"home:{home}", "-P", f"temp:{req.temp_dir}"])
    else:
        template = str(home).replace("%", "%%") + "/" + template
    cmd.extend(["-o", template])
    if req.separate_inputs:
        # Both component downloads reuse a single language-qualified subtitle.
        cmd.extend(["-o", "subtitle:" + str(home).replace("%", "%%") + "/captions.%(ext)s"])


def _append_subtitle_args(cmd: list[str], req: DownloadRequest) -> None:
    mode = req.target_mode
    if mode == "subtitle":
        cmd.append("--skip-download")
    if req.captions == "off" or mode == "audio":
        return
    native_embed = req.captions in ("original", "windows") and not req.custom_mux and mode != "subtitle"
    if native_embed:
        cmd.append("--embed-subs")
    if req.subtitle and req.subtitle.is_auto:
        cmd.append("--write-auto-subs")
    else:
        if (
            not native_embed
            or req.keep_external_subtitles
            or req.include_auto
            or req.captions == "windows"
        ):
            cmd.append("--write-subs")
        if req.include_auto and not req.subtitle:
            cmd.append("--write-auto-subs")
    language = req.subtitle.lang if req.subtitle else req.preferred_sub_langs
    if language and language != "auto":
        cmd.extend(["--sub-langs", language])
    if req.captions in ("windows", "burn", "separate"):
        cmd.extend(["--sub-format", "srt/vtt/ass/ttml/best"])
        if not req.separate_inputs:
            cmd.extend(["--convert-subs", "srt"])
    elif req.subtitle and req.subtitle.ext:
        cmd.extend(["--sub-format", req.subtitle.ext + "/best"])


def _append_format_args(cmd: list[str], req: DownloadRequest) -> None:
    if req.target_mode == "subtitle":
        return
    if not req.custom_format:
        cmd.extend(["-f", _format_expr(req)])
    if req.target_mode == "audio":
        cmd.append("--extract-audio")
        return
    if req.captions == "windows":
        cmd.extend(["-S", "res,fps,vcodec:h264,acodec:aac"])
    elif req.container_format == "mp4":
        cmd.extend(["-S", "ext:mp4:m4a"])
    if req.separate_inputs:
        # The final mux handles AAC framing and timestamps. No intermediate fixup pass.
        cmd.extend(["--fixup", "never"])
        return
    if req.container_format and req.container_format != "auto":
        cmd.extend(["--merge-output-format", req.container_format])
        if not req.custom_mux and "--recode-video" not in (req.arguments or ()):
            cmd.extend(["--remux-video", req.container_format])


def _append_postprocess_args(cmd: list[str], req: DownloadRequest) -> None:
    if req.target_mode == "combined" and not req.fast_postprocess:
        if req.embed_thumbnail:
            cmd.append("--embed-thumbnail")
        if req.embed_metadata:
            cmd.append("--embed-metadata")
            if not req.embed_chapters:
                cmd.append("--no-embed-chapters")
        elif req.embed_chapters:
            cmd.append("--embed-chapters")
        if req.split_chapters:
            cmd.append("--split-chapters")
        if req.sponsorblock_remove:
            cmd.extend(["--sponsorblock-remove", "sponsor"])

    if req.captured:
        # Keep the signed URL out of embedded extractor metadata, including MKV attachments.
        cmd.extend(["--no-embed-info-json", "--no-write-info-json"])
    if req.download_thumbnail:
        cmd.append("--write-thumbnail")

    if (
        req.target_mode != "subtitle"
        and req.clip_enabled
        and (req.clip_start.strip() or req.clip_end.strip())
    ):
        start = req.clip_start.strip() or "00:00:00"
        end = req.clip_end.strip() or "inf"
        cmd.extend(["--download-sections", f"*{start}-{end}"])
        if req.force_keyframes:
            cmd.append("--force-keyframes-at-cuts")


def build_download_command(
    ytdlp_exe: str,
    req: DownloadRequest,
    ffmpeg_exe: str = "",
    aria2c_exe: str = "",
) -> list[str]:
    """Build the full yt-dlp download command from a DownloadRequest."""
    cmd = [
        ytdlp_exe,
        "--ignore-config",
        "--newline",
        "--playlist-items",
        "1",
        "--print",
        f"after_move:{RESULT_PREFIX}%(filepath)j",
        "--no-simulate",
        "--no-quiet",
        "--no-playlist",
        "--progress",
        "--progress-template",
        PROGRESS_TEMPLATE,
    ]
    if ffmpeg_exe:
        cmd.extend(["--ffmpeg-location", ffmpeg_exe])
    cmd.append("--no-overwrites")

    _append_network_auth_args(
        cmd,
        cookie_mode=req.cookie_mode,
        cookie_browser=req.cookie_browser,
        cookie_browser_profile=req.cookie_browser_profile,
        cookie_file=req.cookie_file,
        proxy=req.proxy,
        force_ipv4=req.force_ipv4,
        url=req.url,
        mimic_firefox=req.mimic_firefox,
        custom_referer=req.custom_referer,
    )
    if req.rate_limit.strip():
        cmd.extend(["--limit-rate", req.rate_limit.strip()])
    if req.concurrent_fragments > 1:
        cmd.extend(["-N", str(req.concurrent_fragments)])
    if req.use_aria2c and aria2c_exe:
        conns = max(1, min(MAX_ARIA2_CONNECTIONS, req.aria2c_connections))
        cmd.extend(
            [
                "--downloader",
                aria2c_exe,
                "--downloader",
                "dash,m3u8:native",
                "--downloader-args",
                f"aria2c:-x {conns} -s {conns} -k 1M --summary-interval=1",
            ]
        )

    _append_output(cmd, req)
    _append_subtitle_args(cmd, req)
    _append_format_args(cmd, req)
    _append_postprocess_args(cmd, req)

    cmd.extend(req.arguments if req.arguments is not None else parse_extra_args(req.extra_args))
    cmd.extend(["--", req.url])
    return cmd
