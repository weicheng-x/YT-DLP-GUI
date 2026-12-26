"""Review user-supplied options separately from trusted application arguments."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.constants import CONTAINERS
from app.core.validation import argument_spans

# These switches replace the application's file, progress or process contract.
# Unknown yt-dlp options otherwise pass through, even on newer yt-dlp versions.
_MANAGED = {
    "Choose a folder and filename in Your files. Templates are in Settings.": (
        "-o",
        "--output",
        "-P",
        "--paths",
        "--output-na-placeholder",
        "--force-overwrites",
        "--no-overwrites",
        "-w",
        "--no-force-overwrites",
        "--overwrites",
        "--print-to-file",
        "--download-archive",
        "--output-dir",
        "--output-template",
    ),
    "This option can finish without saving a file. Remove it to download.": (
        "-s",
        "--simulate",
        "--skip-download",
        "--no-download",
        "-j",
        "-J",
        "--dump-json",
        "--dump-single-json",
        "--print",
        "-O",
        "--get-url",
        "-g",
        "-F",
        "--list-formats",
        "--list-subs",
        "--list-thumbnails",
        "--get-title",
        "--list-formats-as-table",
        "--get-filename",
        "-e",
        "--help",
        "--version",
    ),
    "This app manages the process, source links and progress output. Remove that option.": (
        "--",
        "-a",
        "--batch-file",
        "--load-info-json",
        "--config-locations",
        "--config-location",
        "--exec",
        "--exec-before-download",
        "--alias",
        "--use-postprocessor",
        "--plugin-dirs",
        "--progress-template",
        "--no-progress",
        "--no-simulate",
        "--yes-playlist",
        "--print-traffic",
        "--dump-pages",
        "--write-pages",
        "-U",
        "--update",
        "--update-to",
        "--netrc-cmd",
        "--default-search",
        "--enable-file-urls",
        "--ffmpeg-location",
        "--no-playlist",
        "--playlist-items",
        "-I",
        "--preset-alias",
        "-t",
        "--config",
        "--load-pages",
        "--plugin-dir",
    ),
    "Choose the caption mode and language in Download options.": (
        "--no-embed-subs",
        "--embed-subs",
        "--write-subs",
        "--write-sub",
        "--no-write-subs",
        "--write-auto-subs",
        "--write-auto-sub",
        "--write-automatic-subs",
        "--sub-langs",
        "--sub-lang",
        "--convert-subs",
        "--sub-format",
        "--convert-subtitles",
        "--embed-subtitles",
        "--no-write-auto-subs",
    ),
    "Choose Audio only in Save as.": ("-x", "--extract-audio"),
    "Use the clip controls to keep the captions in sync.": ("--download-sections",),
}
_FORMAT = {"--remux-video", "--merge-output-format", "--recode-video"}
_FORMAT_ID = {"-f", "--format"}
_RATE = {"-r", "--limit-rate", "--rate-limit"}
_INPUT = {
    "--cookies",
    "--cookies-from-browser",
    "--username",
    "--password",
    "--video-password",
    "-u",
    "-p",
    "--user-agent",
    "--referer",
    "--add-header",
    "--add-headers",
}
_ERRORS = {name: msg for msg, opts in _MANAGED.items() for name in opts}


@dataclass(frozen=True)
class ArgumentReview:
    tokens: tuple[str, ...]
    format_override: bool = False
    container: str = ""
    rate: str = ""
    conflict: str = ""
    without_conflicts: str = ""


def review_arguments(
    raw: str,
    *,
    container: str,
    rate: str = "",
    captured: bool = False,
    mode: str = "combined",
    allow_format: bool = False,
) -> ArgumentReview:
    spans = argument_spans(raw)
    extra: list[str] = []
    conflicts: list[str] = []
    removed: set[int] = set()
    custom_format = False
    requested = ""
    limit = ""
    if spans and not spans[0][0].startswith("-"):
        raise ValueError("Enter yt-dlp options only, without the executable or a link.")
    i = 0
    while i < len(spans):
        index = i
        token = spans[i][0]
        i += 1
        flag, sep, value = token.partition("=")
        if re.match(r"^-[oPafrpItO][^=]", token):
            flag, sep, value = token[:2], "=", token[2:]
        if (
            flag.startswith("--")
            and len(flag) > 2
            and flag not in _ERRORS
            and flag not in _FORMAT | _FORMAT_ID | _RATE
            and any(k.startswith(flag) for k in _ERRORS.keys() | _FORMAT | _FORMAT_ID | _RATE)
        ):
            raise ValueError("Use full option names in Advanced so conflicts can be checked.")
        if flag in _ERRORS:
            raise ValueError(f"{flag} · {_ERRORS[flag]}")
        if captured and (
            flag
            in _INPUT
            | {
                "--write-info-json",
                "--write-comments",
                "--write-description",
                "--write-link",
                "--write-url-link",
                "--write-webloc-link",
                "--write-desktop-link",
                "--embed-metadata",
                "--embed-info-json",
                "--embed-infojson",
                "--write-infojson",
            }
            or re.match(r"^-[up].+", token)
        ):
            raise ValueError(
                "Remove custom sign-in and page export options for a private Firefox stream."
            )
        if re.match(r"(?i)^https?://", token) and (
            not index
            or spans[index - 1][0]
            not in {
                "--proxy",
                "--referer",
                "--geo-verification-proxy",
                "--source-address",
                "--sponsorblock-api",
            }
        ):
            raise ValueError("Enter video links in the link field or the batch dialog.")
        if flag not in _FORMAT | _FORMAT_ID | _RATE:
            extra.append(token)
            continue
        if not sep:
            if i >= len(spans) or spans[i][0].startswith("-"):
                raise ValueError(f"Add a value after {flag}.")
            value = spans[i][0]
            i += 1
        if not value:
            raise ValueError(f"Add a value after {flag}.")
        conflict = ""
        if flag in _FORMAT:
            if requested and requested != value:
                raise ValueError("Choose one custom output format.")
            if value not in CONTAINERS[:-1] or mode not in ("combined", "video"):
                raise ValueError("Use a single video container with a video download.")
            requested = value
            if requested != container:
                conflict = f"Your custom {value.upper()} format conflicts with {container.upper()}."
            # A remux/merge flag becomes a structured choice. Explicit recoding remains opt-in.
            if flag == "--recode-video":
                extra.extend((flag, value))
        elif flag in _RATE:
            limit = value
            if rate and rate.lower() != value.lower():
                conflict = "Your custom speed limit differs from the selected limit."
        else:
            if mode == "subtitle":
                raise ValueError("Remove the custom video format for subtitles only.")
            if custom_format:
                raise ValueError("Choose one custom format expression.")
            custom_format = True
            if not allow_format:
                conflict = "Your custom format would replace the selected quality and tracks."
            extra.extend(("-f", value))
        if conflict:
            conflicts.append(conflict)
            removed.update(range(index, i))
    return ArgumentReview(
        tuple(extra),
        custom_format,
        requested,
        limit,
        " ".join(conflicts),
        " ".join(raw[a:b] for n, (_, a, b) in enumerate(spans) if n not in removed),
    )
