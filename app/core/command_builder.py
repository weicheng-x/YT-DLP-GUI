"""Pure yt-dlp CLI command construction helpers."""

from __future__ import annotations

from pathlib import Path

from app.constants import (
    DEFAULT_FILENAME_TEMPLATE,
    DEFAULT_SUBTITLE_LANGS,
    FIREFOX_IMPERSONATE_TARGET,
    MAX_ARIA2_CONNECTIONS,
    PROGRESS_TEMPLATE,
)
from app.core.validation import extract_domain_referer, parse_extra_args
from app.models import DownloadRequest

_PRESET_FORMAT_EXPRESSIONS: dict[str, str] = {
    "best": "bestvideo+bestaudio/best",
    "1080": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
    "720": "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
    "480": "bestvideo[height<=480]+bestaudio/best[height<=480]/best",
    "audio": "bestaudio/best",
}


def _preset_format_expr(preset: str, audio_preset: str = "best") -> str:
    if preset == "audio":
        if audio_preset == "medium":
            return "bestaudio[abr<=128]/bestaudio/best"
        return "bestaudio/best"

    height_filter = "" if preset not in ("1080", "720", "480") else f"[height<={preset}]"
    if audio_preset == "none":
        return f"bestvideo{height_filter}/bestvideo"
    if audio_preset == "medium":
        if height_filter:
            return (
                f"bestvideo{height_filter}+bestaudio[abr<=128]/"
                f"bestvideo{height_filter}+bestaudio/best{height_filter}/best"
            )
        return "bestvideo+bestaudio[abr<=128]/bestvideo+bestaudio/best"

    return _PRESET_FORMAT_EXPRESSIONS.get(preset, _PRESET_FORMAT_EXPRESSIONS["best"])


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
    custom_user_agent: str = "",
    custom_cookie_header: str = "",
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

    if custom_user_agent.strip() and not mimic_firefox:
        cmd.extend(["--user-agent", custom_user_agent.strip()])
    if custom_cookie_header.strip():
        cmd.extend(["--add-headers", f"Cookie:{custom_cookie_header.strip()}"])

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
    custom_user_agent: str = "",
    custom_cookie_header: str = "",
) -> list[str]:
    """Build the yt-dlp command used to extract video metadata JSON."""
    cmd = [
        ytdlp_exe,
        "--dump-single-json",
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
        custom_user_agent=custom_user_agent,
        custom_cookie_header=custom_cookie_header,
    )
    cmd.extend(parse_extra_args(extra_args))
    cmd.extend(["--", url])
    return cmd


def _same_directory(dir_a: str, dir_b: str) -> bool:
    try:
        return Path(dir_a).resolve() == Path(dir_b).resolve()
    except OSError:
        return dir_a.strip().lower() == dir_b.strip().lower()


def _resolve_output_targets(req: DownloadRequest) -> tuple[bool, str, str, str, str]:
    """Return (is_dir_target, home_dir, temp_dir, exact_target, template_target).

    When temp_dir is active (and distinct from home_dir), exact_target and
    template_target are relative filenames so yt-dlp applies -P home: and -P temp:.
    """
    out_path = Path(req.output_path)
    is_dir_target = out_path.is_dir() or not out_path.suffix
    raw_temp = req.temp_dir.strip()
    if is_dir_target:
        home_dir = str(out_path)
        tpl = (req.filename_template or DEFAULT_FILENAME_TEMPLATE).strip()
        rel_template = f"{tpl}.%(ext)s"
        if raw_temp and not _same_directory(home_dir, raw_temp):
            return True, home_dir, raw_temp, rel_template, rel_template
        full_template = str(out_path / rel_template)
        return True, "", "", full_template, full_template

    home_dir = str(out_path.parent)
    rel_template = f"{out_path.stem}.%(ext)s"
    if raw_temp and not _same_directory(home_dir, raw_temp):
        return False, home_dir, raw_temp, out_path.name, rel_template
    out_stem = str(out_path.with_suffix(""))
    return False, "", "", str(out_path), f"{out_stem}.%(ext)s"


def _append_subtitle_args(cmd: list[str], req: DownloadRequest) -> None:
    if req.mode == "subtitle":
        cmd.append("--skip-download")
        if req.subtitle:
            cmd.append("--write-auto-subs" if req.subtitle.is_auto else "--write-subs")
            cmd.extend(["--sub-langs", req.subtitle.lang])
        else:
            cmd.append("--write-subs")
        return

    if req.mode != "combined":
        return

    if req.subtitle is not None:
        if req.subtitle.is_auto:
            cmd.append("--write-auto-subs")
            if req.embed_subtitles:
                cmd.append("--embed-subs")
        elif req.embed_subtitles:
            cmd.append("--embed-subs")
            if req.keep_external_subtitles:
                cmd.append("--write-subs")
        else:
            cmd.append("--write-subs")
        cmd.extend(["--sub-langs", req.subtitle.lang])
        return

    if req.auto_sub_fallback:
        if req.embed_subtitles:
            cmd.append("--embed-subs")
            if req.keep_external_subtitles:
                cmd.append("--write-subs")
        else:
            cmd.append("--write-subs")
        sub_langs = (req.preferred_sub_langs or DEFAULT_SUBTITLE_LANGS).strip()
        cmd.extend(["--sub-langs", sub_langs or DEFAULT_SUBTITLE_LANGS])


def _append_format_args(
    cmd: list[str],
    req: DownloadRequest,
    is_dir_target: bool,
    exact_target: str,
    template_target: str,
) -> None:
    if req.mode == "subtitle":
        cmd.extend(["-o", template_target])
        return
    if req.mode == "video":
        fmt_expr = f"{req.video_format_id}/bestvideo" if req.video_format_id else "bestvideo"
        cmd.extend(["-f", fmt_expr, "-o", template_target])
        return
    if req.mode == "audio":
        fmt_expr = f"{req.audio_format_id}/bestaudio" if req.audio_format_id else "bestaudio"
        cmd.extend(["-f", fmt_expr, "-o", template_target])
        return

    is_preset_mode = not req.video_format_id and not req.audio_format_id
    if req.video_format_id and req.audio_format_id:
        fmt_expr = (
            f"{req.video_format_id}+{req.audio_format_id}/"
            f"{req.video_format_id}+bestaudio/bestvideo+bestaudio/best"
        )
    elif req.video_format_id:
        fmt_expr = f"{req.video_format_id}/bestvideo+bestaudio/best"
    elif req.audio_format_id:
        fmt_expr = f"{req.audio_format_id}/bestaudio/best"
    else:
        fmt_expr = _preset_format_expr(req.quality_preset, req.audio_quality_preset)
    cmd.extend(["-f", fmt_expr])

    if is_preset_mode and req.container_format == "mp4" and req.quality_preset != "audio":
        cmd.extend(["-S", "ext:mp4:m4a"])

    use_container = (
        bool(req.container_format)
        and req.container_format != "auto"
        and req.quality_preset != "audio"
    )
    if use_container:
        cmd.extend(["--merge-output-format", req.container_format])
    if use_container and not is_dir_target:
        cmd.extend(["-o", exact_target])
    else:
        cmd.extend(["-o", template_target])


def _append_postprocess_args(cmd: list[str], req: DownloadRequest) -> None:
    if req.mode == "combined" and not req.fast_postprocess:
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

    if req.download_thumbnail:
        cmd.append("--write-thumbnail")

    if req.clip_enabled and (req.clip_start.strip() or req.clip_end.strip()):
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
        "--newline",
        "--no-playlist",
        "--progress",
        "--progress-template",
        PROGRESS_TEMPLATE,
    ]
    if ffmpeg_exe:
        cmd.extend(["--ffmpeg-location", ffmpeg_exe])
    if req.force_overwrite:
        cmd.append("--force-overwrites")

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
        custom_user_agent=req.custom_user_agent,
        custom_cookie_header=req.custom_cookie_header,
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

    is_dir_target, home_dir, temp_dir, exact_target, template_target = _resolve_output_targets(req)
    if home_dir and temp_dir:
        cmd.extend(["-P", f"home:{home_dir}", "-P", f"temp:{temp_dir}"])
    _append_format_args(cmd, req, is_dir_target, exact_target, template_target)
    _append_subtitle_args(cmd, req)
    _append_postprocess_args(cmd, req)

    cmd.extend(parse_extra_args(req.extra_args))
    cmd.extend(["--", req.url])
    return cmd
