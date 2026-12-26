"""Local media checks and FFmpeg recipes. All mux inputs are local files."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.models import DownloadRequest

TEXT_CODECS = frozenset(
    ("subrip", "srt", "mov_text", "ass", "ssa", "webvtt", "text", "ttml", "microdvd", "sami")
)
SUBTITLE_EXTENSIONS = frozenset(
    (
        ".srt",
        ".vtt",
        ".ass",
        ".ssa",
        ".ttml",
        ".lrc",
        ".srv1",
        ".srv2",
        ".srv3",
        ".smi",
        ".dfxp",
        ".json3",
    )
)
LANGUAGE_CODES = dict(
    pair.split(":")
    for pair in [
        "en:eng",
        "ja:jpn",
        "zh:chi",
        "fr:fre",
        "es:spa",
        "de:ger",
        "it:ita",
        "nl:dut",
        "ko:kor",
        "ru:rus",
        "pt:por",
        "ar:ara",
        "hi:hin",
        "vi:vie",
        "th:tha",
        "ms:may",
        "id:ind",
        "pl:pol",
        "tr:tur",
        "sv:swe",
        "el:gre",
        "da:dan",
        "he:heb",
        "cs:cze",
        "fa:per",
        "fi:fin",
        "no:nor",
        "ta:tam",
        "hu:hun",
        "uk:ukr",
        "tl:tgl",
        "bn:ben",
        "te:tel",
        "ro:rum",
        "ca:cat",
    ]
)


def language_tag(name: str) -> str:
    code = re.split("[-_]", name.lower())[0]
    code = {
        "deu": "ger",
        "fra": "fre",
        "zho": "chi",
        "nld": "dut",
        "ces": "cze",
        "ell": "gre",
        "fas": "per",
        "msa": "may",
        "ron": "rum",
    }.get(code, code)
    return LANGUAGE_CODES.get(code, code if re.fullmatch("[a-z]{2,3}", code) else "und")


@dataclass(frozen=True)
class TextTrack:
    index: int
    language: str
    codec: str
    title: str

    @property
    def supported(self) -> bool:
        return self.codec in TEXT_CODECS


def text_tracks(probe: dict[str, Any]) -> list[TextTrack]:
    return [
        TextTrack(
            int(s["index"]),
            s.get("tags", {}).get("language", "und"),
            s.get("codec_name", ""),
            s.get("tags", {}).get("title", ""),
        )
        for s in probe.get("streams", [])
        if s["codec_type"] == "subtitle"
    ]


def av_signature(data: dict[str, Any]) -> tuple[str, tuple[str, ...]]:
    """A Windows copy contains the main video and every audio track in order."""
    streams = data.get("streams", [])
    video = next(
        (
            s["codec_name"]
            for s in streams
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        "",
    )
    return video, tuple(s["codec_name"] for s in streams if s.get("codec_type") == "audio")


def check_media(req: DownloadRequest, data: dict[str, Any], languages: list[str]) -> list[str]:
    """Check only the properties promised by this plan. Missing optional text is visible."""
    streams = data.get("streams", [])
    vs = [
        s
        for s in streams
        if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
    ]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    mode = req.target_mode
    if mode == "audio":
        if vs or not audio:
            raise ValueError("The result is not an audio-only file.")
        return []
    if not vs:
        raise ValueError("The download contains no video.")
    if mode == "combined" and not audio:
        raise ValueError("The video has no audio track. Choose Video only for a silent video.")
    if mode == "video" and audio:
        raise ValueError("The video still has audio.")
    if (
        not req.custom_format
        and req.quality_preset in ("480", "720", "1080")
        and vs[0].get("height", 0) > int(req.quality_preset)
    ):
        raise ValueError("The video exceeds the requested quality limit.")
    allowed = {"mkv": "matroska", "mp4": "mp4", "webm": "webm"}
    if req.container_format in allowed and allowed[req.container_format] not in data["format"][
        "format_name"
    ].split(","):
        raise ValueError(f"The file is not the requested {req.container_format.upper()} container.")
    notes = []
    tracks = text_tracks(data)
    if req.captions == "windows":
        valid = [s for s in tracks if s.codec == "subrip"]
        if len(valid) < len(languages) or mode == "copy" and not valid:
            raise ValueError("The new file is missing the requested SRT subtitle track.")
        for tag in languages:
            if tag != "und" and not any(language_tag(s.language) == tag for s in valid):
                raise ValueError("The subtitle language changed during conversion.")
        if not valid:
            notes.append("No matching subtitles were available.")
    if req.captions == "original" and not tracks:
        notes.append("No compatible subtitle track was embedded.")
    return notes


def copy_command(ffmpeg: str, req: DownloadRequest, output: Path) -> list[str]:
    """Convert only the selected text stream. Never write to the input file."""
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-n",
        "-protocol_whitelist",
        "file",
        "-i",
        req.url,
    ]
    if req.copy_sidecar:
        cmd += ["-protocol_whitelist", "file", "-i", req.copy_sidecar]
        selected = "1:s:0"
    elif req.copy_stream is not None:
        selected = f"0:{req.copy_stream}"
    else:
        raise ValueError("Select a text subtitle track or add an SRT file.")
    return cmd + [
        "-map",
        "0:V:0",
        "-map",
        "0:a?",
        "-map",
        selected,
        "-map_chapters",
        "0",
        "-c",
        "copy",
        "-c:s",
        "srt",
        "-metadata:s:s:0",
        "language=" + language_tag(req.copy_language),
        "-disposition:s:0",
        "default",
        str(output),
    ]


def mux_command(
    ffmpeg: str, req: DownloadRequest, inputs: list[Path], subs: list[tuple[str, Path]], output: Path
) -> list[str]:
    """One pass for video, audio and all selected text. Burn-in alone re-encodes video."""
    burn = req.captions == "burn"
    if burn and len(subs) != 1:
        raise ValueError("Always visible requires one available text subtitle track.")
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n"]
    for path in inputs:
        cmd += ["-protocol_whitelist", "file", "-i", str(path)]
    if not burn:
        for _, path in subs:
            cmd += ["-protocol_whitelist", "file", "-i", str(path)]
    cmd += ["-map", "0:V:0"]
    if req.target_mode != "video":
        cmd += ["-map", "1:a:0" if len(inputs) == 2 else "0:a?"]
    cmd += ["-map_metadata", "0", "-map_chapters", "0", "-c", "copy"]
    if burn:
        # A constant local basename avoids escaping filter expressions and drive letters.
        codec = "libvpx-vp9" if output.suffix == ".webm" else "libx264"
        cmd += ["-vf", "subtitles=burn.srt", "-c:v", codec, "-crf", "18"]
        if codec == "libx264":
            cmd += ["-preset", "veryfast", "-pix_fmt", "yuv420p"]
        else:
            cmd += ["-b:v", "0"]
    else:
        for i, (lang, _) in enumerate(subs):
            cmd += [
                "-map",
                f"{len(inputs) + i}:s:0",
                f"-metadata:s:s:{i}",
                "language=" + language_tag(lang),
                f"-metadata:s:s:{i}",
                "title=" + lang,
                f"-disposition:s:{i}",
                "default" if i == 0 else "0",
            ]
        if subs:
            if req.captions == "windows":
                cmd += ["-c:s", "srt"]
            elif output.suffix == ".mp4":
                cmd += ["-c:s", "mov_text"]
            elif output.suffix == ".webm":
                cmd += ["-c:s", "webvtt"]
    return cmd + [str(output)]


def clip_srt(text: str, start: float, end: float) -> str:
    """Trim crossing cues, shift timestamps to zero and preserve Unicode and multiline text."""

    def ms(value: str) -> int:
        h, m, s, f = map(int, re.split("[:,.]", value))
        return ((h * 60 + m) * 60 + s) * 1000 + f

    def stamp(t: int) -> str:
        h, t = divmod(t, 3600000)
        m, t = divmod(t, 60000)
        s, f = divmod(t, 1000)
        return f"{h:02}:{m:02}:{s:02},{f:03}"

    first = round(start * 1000)
    last = round(end * 1000) if end != float("inf") else 10**15
    cues: list[str] = []
    for block in re.split(r"\n[ \t]*\n", text.replace("\r", "").strip()):
        lines = block.splitlines()
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        a, b = lines[1].split("-->", 1)
        lo = max(first, ms(a.strip()))
        hi = min(last, ms(b.split()[0]))
        if hi > lo:
            cues.append(
                "\n".join(
                    [str(len(cues) + 1), f"{stamp(lo - first)} --> {stamp(hi - first)}", *lines[2:]]
                )
            )
    return "\n\n".join(cues) + ("\n\n" if cues else "")
