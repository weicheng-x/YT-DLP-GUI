"""One cancellable media operation, independent of Qt and queue scheduling."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from app.constants import PROGRESS_EMIT_INTERVAL_SECS, PROGRESS_PREFIX, RESULT_PREFIX
from app.core.command_builder import build_download_command
from app.core.media import (
    SUBTITLE_EXTENSIONS,
    TEXT_CODECS,
    av_signature,
    check_media,
    clip_srt,
    copy_command,
    language_tag,
    mux_command,
    text_tracks,
)
from app.core.planner import Tools
from app.core.progress_parser import (
    apply_aria2_line,
    apply_progress_payload,
    detect_destination_path,
    detect_postprocess_status,
    detect_stream_stage,
)
from app.core.validation import clip_seconds, redact_text, sanitize_filename
from app.models import DownloadRequest, JobResult, JobState, ProgressInfo
from app.services.output import Artifact, Conflict, Workspace
from app.services.process_utils import Cancelled, ProcessControl, burn_supported

_IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".avif"}


def probe_file(
    exe: str, path: Path, control: ProcessControl, *, subtitle: bool = False
) -> dict[str, Any]:
    if not exe:
        raise ValueError("FFprobe could not be found. Select an FFmpeg installation with FFprobe.")
    args = [exe, "-v", "error", "-protocol_whitelist", "file,pipe,crypto,data"]
    if subtitle:
        # The copy and mux commands use the first subtitle stream in a sidecar.
        args += ["-select_streams", "s:0", "-count_packets"]
    args += [
        "-show_entries",
        "format=format_name,duration:stream=index,codec_type,codec_name,height,nb_read_packets:stream_disposition=attached_pic:stream_tags=language,title,NUMBER_OF_FRAMES,DURATION",
        "-of",
        "json",
        str(path),
    ]
    data = json.loads(control.run(args, timeout=35))
    if not data.get("streams"):
        raise ValueError("No playable tracks were found.")
    return data


def build_copy_request(
    source: Path, folder: Path, index: int | None, language: str, sidecar: Path | None = None
) -> DownloadRequest:
    if not source.is_file():
        raise ValueError("Choose an existing local video.")
    if sidecar and not sidecar.is_file():
        raise ValueError("The selected subtitle file is missing.")
    if index is None and not sidecar:
        raise ValueError("Choose a text track or add a separate subtitle file.")
    return DownloadRequest(
        url=str(source.absolute()),
        mode="copy",
        target_kind="file",
        caption_mode="windows",
        output_path=str(folder / (sanitize_filename(source.stem) + ".windows.mkv")),
        copy_stream=index,
        copy_language=language,
        copy_sidecar=str(sidecar.absolute()) if sidecar else "",
    )


class MediaOperation:
    """An attempt owns all scratch files and emits a single completed result."""

    def __init__(
        self,
        req: DownloadRequest,
        tools: Tools,
        control: ProcessControl,
        progress: Callable[[ProgressInfo], None],
        log_line: Callable[[str], None],
        ask: Callable[[Conflict], None] | None = None,
    ) -> None:
        self.req = req
        self.tools = tools
        self.control = control
        self.progress = progress
        self.log_line = log_line
        self.ask = ask
        self.current = ProgressInfo(
            downloader="aria2c" if req.use_aria2c and tools.aria2c else "Native"
        )
        self.destinations: list[Path] = []
        self.notes: list[str] = []
        self._last = 0.0
        self._streams = 0
        self.space: Workspace

    def stage(self, name: str) -> None:
        self.current.status = name
        self.current.speed_bytes = 0
        self.progress(replace(self.current))
        self.log_line(name)

    def _consume_line(self, line: str) -> None:
        if line.startswith(RESULT_PREFIX):
            path = json.loads(line[len(RESULT_PREFIX) :])
            if not isinstance(path, str):
                raise ValueError("Invalid output path from yt-dlp.")
            result = Path(path)
            if result not in self.destinations:
                self.destinations.append(result)
            return
        p = self.current
        if line.startswith(PROGRESS_PREFIX):
            apply_progress_payload(line[len(PROGRESS_PREFIX) :], p)
        elif p.downloader == "aria2c" and apply_aria2_line(line, p):
            pass
        else:
            dest = detect_destination_path(line)
            if dest and line.startswith("[download]"):
                stage = detect_stream_stage(dest, self._streams)
                if (
                    self.req.target_mode == "audio"
                    and stage != "Subtitles"
                    or self.req.separate_inputs
                    and self.destinations
                    and stage != "Subtitles"
                ):
                    stage = "Audio"
                if stage != "Subtitles":
                    self._streams += 1
                self.current = ProgressInfo(
                    downloader=p.downloader, stream_stage=stage, status=f"Downloading {stage}"
                )
                self.progress(replace(self.current))
            elif stage_name := detect_postprocess_status(line):
                self.stage(stage_name.rstrip("."))
            elif line.startswith("WARNING:") and not self.req.captured:
                self.log_line(redact_text(line)[:500])
            return
        now = time.monotonic()
        if p.percent >= 100 or now - self._last >= PROGRESS_EMIT_INTERVAL_SECS:
            self.progress(replace(p))
            self._last = now

    def run(self) -> JobResult:
        area = None
        try:
            self.control.check()
            self.tools.check(self.req)
            if (
                self.req.collision == "skip"
                and not self.req.is_folder
                and self.req.target_mode in ("combined", "video")
                and self.req.container_format != "auto"
                and Path(self.req.output_path).is_file()
            ):
                return JobResult(JobState.SKIPPED, "An existing file was kept.")
            if self.req.captions == "burn" and not burn_supported(self.tools.ffmpeg, self.control):
                raise ValueError(
                    "Always visible needs the FFmpeg subtitles filter (libass). Choose Windows captions or a separate SRT instead."
                )
            area = self.space = Workspace(self.req)
            items = self._copy() if self.req.mode == "copy" else self._download()
            self.control.check()
            self.stage("Saving files")
            files = area.publish(items, self.control, self.ask)
            if not files:
                return JobResult(JobState.SKIPPED, "An existing file was kept.")
            if self.notes:
                return JobResult(JobState.WARNING, " ".join(dict.fromkeys(self.notes)), files)
            return JobResult(JobState.DONE, "Done", files)
        except Cancelled:
            return JobResult(JobState.CANCELLED, "Cancelled")
        except (
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
            IndexError,
            subprocess.SubprocessError,
        ) as exc:
            # Keep useful downloaded inputs if final processing or publication fails.
            recovery = ""
            if area is not None:
                recovery = area.close(keep=bool(self.destinations) and not self.req.captured)
                area = None
            message = redact_text(str(exc)) or type(exc).__name__
            if self.req.captured and isinstance(exc, (RuntimeError, subprocess.SubprocessError)):
                message = "Firefox download failed. The link may have expired. Capture again."
            return JobResult(JobState.FAILED, message, recovery_dir=recovery)
        finally:
            if area is not None:
                area.close()

    def _verify_subtitle(self, path: Path) -> None:
        """A timestamp without text isn't a usable subtitle cue."""
        try:
            data = probe_file(self.tools.ffprobe, path, self.control, subtitle=True)
        except (RuntimeError, ValueError) as exc:
            raise ValueError("Could not read the subtitle file. Choose a timed text track.") from exc
        stream = data["streams"][0]
        packets = str(stream.get("nb_read_packets", ""))
        if stream.get("codec_name") not in TEXT_CODECS or not packets.isdecimal() or int(packets) < 1:
            raise ValueError("The subtitle file has no usable timed text cues.")

    def _copy(self) -> list[Artifact]:
        req = self.req
        self.stage("Checking source")
        original = Path(req.url)
        source = self.probe(original)
        if req.copy_sidecar:
            self._verify_subtitle(Path(req.copy_sidecar))
        elif not any(
            track.index == req.copy_stream and track.supported for track in text_tracks(source)
        ):
            raise ValueError("Select a text subtitle track or supply an SRT file.")
        output = self.space.ready / Path(req.output_path).name
        self.stage("Copying picture and sound · converting subtitles")
        self.control.run(copy_command(self.tools.ffmpeg, req, output))
        copied = self._verify(output, [language_tag(req.copy_language)])
        if copied and av_signature(source) != av_signature(copied):
            raise ValueError("The copy did not retain the original video and audio codecs.")
        return [Artifact(output, output.name)]

    def probe(self, source: Path) -> dict[str, Any]:
        return probe_file(self.tools.ffprobe, source, self.control)

    def _verify(self, media: Path, langs: list[str]) -> dict[str, Any] | None:
        self.stage("Checking file")
        self.space.require_owned(media)
        if not self.tools.ffprobe:
            self.notes.append("Saved without a stream check. Install FFprobe to verify tracks.")
            return None
        data = self.probe(media)
        self.notes.extend(check_media(self.req, data, langs))
        if self.req.captions == "windows" and langs:
            for stream in data["streams"]:
                tags = stream.get("tags", {})
                duration = tags.get("DURATION", "")
                if stream.get("codec_type") == "subtitle" and (
                    tags.get("NUMBER_OF_FRAMES") == "0" or duration and not duration.strip("0:.")
                ):
                    raise ValueError("The converted subtitle track is empty.")
        return data

    def _subtitles(self, files: list[Path]) -> list[tuple[str, Path]]:
        subs = []
        req = self.req
        for n, path in enumerate(files):
            self.space.require_owned(path)
            lang = req.subtitle.lang if req.subtitle else path.stem.rsplit(".", 1)[-1]
            if req.captions in ("separate", "windows", "burn") and (
                req.clip_enabled
                or path.suffix.lower() != ".srt"
                and (req.keep_external_subtitles or req.captions != "windows")
            ):
                if path.suffix.lower() != ".srt":
                    converted = self.space.ready / f"text-{n}.srt"
                    self.control.run(
                        [
                            self.tools.ffmpeg,
                            "-v",
                            "error",
                            "-nostdin",
                            "-n",
                            "-protocol_whitelist",
                            "file",
                            "-i",
                            str(path),
                            "-c:s",
                            "srt",
                            str(converted),
                        ]
                    )
                    path = converted
                if req.clip_enabled:
                    body = clip_srt(
                        path.read_text(encoding="utf-8-sig"),
                        clip_seconds(req.clip_start),
                        clip_seconds(req.clip_end or "inf"),
                    )
                    if not body:
                        continue
                    path = self.space.ready / f"clipped-{n}.srt"
                    path.write_text(body, encoding="utf-8")
            if req.target_mode == "subtitle" or req.captions == "burn":
                self._verify_subtitle(path)
            elif (
                req.captions in ("windows", "separate")
                and path.suffix.lower() == ".srt"
                and "-->" not in path.read_text(encoding="utf-8-sig")
            ):
                raise ValueError("The subtitle file has no timed cues.")
            subs.append((lang, path))
        return subs

    def _download(self) -> list[Artifact]:
        req = self.req
        cmd = build_download_command(
            self.tools.ytdlp, self.space.request, self.tools.ffmpeg, self.tools.aria2c
        )
        self.stage("Starting download")
        self.control.run(
            cmd, cwd=self.space.stage, on_line=self._consume_line, private_link=req.captured
        )
        self.control.check()
        staged = [p for p in self.space.stage.iterdir() if p.is_file() and not p.is_symlink()]
        raw = [p for p in staged if p.suffix.lower() in SUBTITLE_EXTENSIONS]
        subs = self._subtitles(sorted(raw)) if req.captions != "off" else []
        files = []
        if req.target_mode == "subtitle":
            if not subs:
                raise ValueError(
                    "No matching subtitles were available. Choose another language or enable automatic captions."
                )
            first = raw[0].stem.rsplit(".", 1)[0]
            stem = sanitize_filename(first)
        else:
            expected = 2 if req.separate_inputs else 1
            if len(self.destinations) != expected:
                raise ValueError(
                    "The requested media was not delivered. Check the selected tracks and custom options."
                )
            for path in self.destinations:
                self.space.require_owned(path)
            primary = self.destinations[0]
            stem = primary.stem
            if req.separate_inputs:
                stem = stem.removesuffix(".f" + str(req.video_format_id))
            stem = sanitize_filename(stem)
            if req.custom_mux:
                primary = self._mux(stem, subs)
            langs = [language_tag(lang) for lang, _ in subs] if req.captions == "windows" else []
            self._verify(primary, langs)
            files.append(Artifact(primary, stem + primary.suffix))
        if req.captions in ("external", "separate") or req.keep_external_subtitles:
            if not subs:
                self.notes.append("The requested separate subtitles were unavailable.")
            for lang, path in subs:
                suffix = ".srt" if req.captions in ("separate", "windows") else path.suffix
                if suffix == ".srt" and path.suffix.lower() != ".srt":
                    raise ValueError("The subtitle format could not be converted to SRT.")
                files.append(Artifact(path, f"{stem}.{sanitize_filename(lang)}{suffix}", stem))
        if req.download_thumbnail and not any(p.suffix.lower() in _IMAGES for p in staged):
            self.notes.append("No thumbnail was available.")
        for p in staged:
            if p in self.destinations or p in raw or p.name.endswith((".part", ".ytdl")):
                continue
            # Retain chapter files, thumbnails and user-requested companion files.
            if p.suffix.lower() in _IMAGES or req.split_chapters or req.arguments:
                files.append(Artifact(p, p.name))
        return files

    def _mux(self, stem: str, subs: list[tuple[str, Path]]) -> Path:
        req = self.req
        src = self.destinations[0]
        ext = "." + req.container_format if req.container_format != "auto" else src.suffix.lower()
        embed = subs if req.captions in ("windows", "burn", "original") else []
        if (
            not embed
            and req.captions != "burn"
            and not req.separate_inputs
            and req.target_mode != "video"
            and src.suffix.lower() == ext
        ):
            return src
        output = self.space.ready / (stem + ext)
        if req.captions == "burn":
            if len(embed) != 1:
                raise ValueError("Always visible needs a single available subtitle track.")
            self.stage("Encoding video with permanent captions")
            shutil.copyfile(embed[0][1], self.space.ready / "burn.srt")
        else:
            self.stage(
                ("Merging video, audio and subtitles" if embed else "Merging video and audio")
                if req.separate_inputs
                else "Preparing video"
            )
        cmd = mux_command(self.tools.ffmpeg, req, self.destinations, embed, output)
        try:
            self.control.run(cmd, cwd=self.space.ready)
        except RuntimeError as exc:
            if req.captions == "burn":
                raise ValueError(
                    "Cannot burn captions. Use FFmpeg with libass and a compatible video encoder. "
                    + str(exc)
                ) from exc
            raise ValueError(
                "The selected tracks cannot be combined in this container. " + str(exc)
            ) from exc
        return output
