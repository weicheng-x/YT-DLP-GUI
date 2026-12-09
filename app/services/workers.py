"""Qt background worker threads for analysis, downloading, updates, and probing."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.constants import (
    DOWNLOAD_URL_TIMEOUT_SECS,
    HTTP_USER_AGENT,
    PROGRESS_EMIT_INTERVAL_SECS,
    PROGRESS_PREFIX,
    THUMBNAIL_TIMEOUT_SECS,
    YTDLP_RELEASE_URL,
)
from app.core.format_parser import parse_video_info
from app.core.progress_parser import (
    apply_aria2_line,
    apply_progress_payload,
    detect_destination_path,
    detect_postprocess_status,
    detect_stream_stage,
)
from app.core.validation import redact_command_for_log
from app.models import ProgressInfo
from app.services.firefox_env import probe_firefox_env
from app.services.process_utils import (
    creation_flags,
    kill_process_tree,
    query_tool_version,
    subprocess_env,
)

logger = logging.getLogger(__name__)


class AnalyzeWorker(QThread):
    """Runs yt-dlp --dump-single-json in a background thread."""

    finished_analyze = Signal(object)  # VideoInfo
    failed = Signal(str)
    log_line = Signal(str)

    def __init__(self, cmd: list[str], url: str, parent=None) -> None:
        super().__init__(parent)
        self.cmd = cmd
        self.url = url
        self._proc: subprocess.Popen[str] | None = None
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True
        kill_process_tree(self._proc)

    def run(self) -> None:
        self.log_line.emit(f"$ {redact_command_for_log(self.cmd)}")
        try:
            self._proc = subprocess.Popen(
                self.cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creation_flags(),
                env=subprocess_env(),
            )
            stdout, stderr = self._proc.communicate()
            if self._cancelled:
                self.failed.emit("Analysis cancelled.")
                return
            if self._proc.returncode != 0:
                err_text = (stderr or stdout or "yt-dlp failed to analyze URL.").strip()
                self.log_line.emit(err_text)
                last_line = err_text.splitlines()[-1] if err_text.splitlines() else err_text
                self.failed.emit(last_line)
                return

            raw = stdout.strip()
            json_start = raw.find("{")
            if json_start == -1:
                self.failed.emit("No metadata returned by yt-dlp.")
                return
            data = json.loads(raw[json_start:])
            info = parse_video_info(self.url, data)
            self.log_line.emit(
                f"Analyzed: {info.title} "
                f"({len(info.video_formats)} video, {len(info.audio_formats)} audio, "
                f"{len(info.subtitles)} subs)"
            )
            self.finished_analyze.emit(info)
        except FileNotFoundError:
            self.failed.emit("yt-dlp executable not found. Check Options -> Executable Paths.")
        except json.JSONDecodeError as exc:
            self.failed.emit(f"Failed to parse yt-dlp JSON output: {exc}")
        except (OSError, subprocess.SubprocessError) as exc:
            self.failed.emit(str(exc))


class DownloadWorker(QThread):
    """Runs a single yt-dlp download command and emits live progress updates."""

    progress_updated = Signal(str, object)  # job_id, ProgressInfo
    destination_detected = Signal(str, str)  # job_id, path
    log_line = Signal(str)
    finished_download = Signal(str, bool, str)  # job_id, ok, message

    def __init__(
        self,
        job_id: str,
        cmd: list[str],
        downloader_name: str = "Native",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.job_id = job_id
        self.cmd = cmd
        self.downloader_name = downloader_name
        self._proc: subprocess.Popen[str] | None = None
        self._cancelled = False
        self._completed_streams = 0
        self._stream_finished = False
        self._last_progress_emit = 0.0

    def cancel(self) -> None:
        self._cancelled = True
        kill_process_tree(self._proc)

    def _consume_line(self, line: str, progress: ProgressInfo) -> str | None:
        if line.startswith(PROGRESS_PREFIX):
            apply_progress_payload(line[len(PROGRESS_PREFIX):], progress)
            if progress.status == "Finalizing...":
                self._stream_finished = True
            now = time.monotonic()
            if (
                progress.status == "Finalizing..."
                or progress.percent >= 100.0
                or (now - self._last_progress_emit) >= PROGRESS_EMIT_INTERVAL_SECS
            ):
                self._last_progress_emit = now
                self.progress_updated.emit(self.job_id, replace(progress))
            return None

        self.log_line.emit(line)
        dest = detect_destination_path(line)
        if dest:
            self.destination_detected.emit(self.job_id, dest)
            if "[download]" in line:
                if self._stream_finished:
                    self._completed_streams += 1
                    self._stream_finished = False
                    progress.downloaded_bytes = 0.0
                    progress.total_bytes = 0.0
                    progress.percent = 0.0
                progress.stream_stage = detect_stream_stage(dest, self._completed_streams)

        stage_status = detect_postprocess_status(line)
        if stage_status:
            progress.status = stage_status
            progress.speed_bytes = 0.0
            self._last_progress_emit = time.monotonic()
            self.progress_updated.emit(self.job_id, replace(progress))
        elif self.downloader_name.lower() == "aria2c" and apply_aria2_line(line, progress):
            now = time.monotonic()
            if (
                progress.percent >= 100.0
                or (now - self._last_progress_emit) >= PROGRESS_EMIT_INTERVAL_SECS
            ):
                self._last_progress_emit = now
                self.progress_updated.emit(self.job_id, replace(progress))

        if line.startswith("ERROR:"):
            return line
        return None

    def _finalize(self, code: int, last_error: str, progress: ProgressInfo) -> None:
        if self._cancelled:
            progress.status = "Cancelled"
            self.progress_updated.emit(self.job_id, replace(progress))
            self.finished_download.emit(self.job_id, False, "Download cancelled.")
        elif code == 0:
            if progress.total_bytes > 0:
                progress.downloaded_bytes = progress.total_bytes
            progress.percent = 100.0
            progress.status = "Done"
            self.progress_updated.emit(self.job_id, replace(progress))
            self.finished_download.emit(self.job_id, True, "Done")
        else:
            progress.status = "Error"
            self.progress_updated.emit(self.job_id, replace(progress))
            msg = last_error or f"yt-dlp exited with code {code}"
            self.finished_download.emit(self.job_id, False, msg)

    def run(self) -> None:
        self._completed_streams = 0
        self._stream_finished = False
        self._last_progress_emit = 0.0
        self.log_line.emit(f"[{self.job_id}] $ {redact_command_for_log(self.cmd)}")
        progress = ProgressInfo(downloader=self.downloader_name, status="Starting...")
        self.progress_updated.emit(self.job_id, replace(progress))

        try:
            self._proc = subprocess.Popen(
                self.cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creation_flags(),
                env=subprocess_env(),
            )
            assert self._proc.stdout is not None
            last_error = ""
            for raw_line in self._proc.stdout:
                if self._cancelled:
                    break
                line = raw_line.strip()
                if not line:
                    continue
                err = self._consume_line(line, progress)
                if err:
                    last_error = err
            code = self._proc.wait()
            self._finalize(code, last_error, progress)
        except FileNotFoundError:
            progress.status = "Error"
            self.progress_updated.emit(self.job_id, replace(progress))
            self.finished_download.emit(self.job_id, False, "yt-dlp executable not found.")
        except (OSError, subprocess.SubprocessError) as exc:
            progress.status = "Error"
            self.progress_updated.emit(self.job_id, replace(progress))
            self.finished_download.emit(self.job_id, False, str(exc))


class UpdateWorker(QThread):
    """Updates yt-dlp via -U or downloads official standalone release when pip-managed."""

    log_line = Signal(str)
    finished_update = Signal(bool, str)

    def __init__(self, ytdlp_exe: str, managed_dir: Path, parent=None) -> None:
        super().__init__(parent)
        self.ytdlp_exe = ytdlp_exe
        self.managed_dir = managed_dir

    def _download_standalone_release(self) -> tuple[bool, str]:
        self.managed_dir.mkdir(parents=True, exist_ok=True)
        fname = "yt-dlp.exe" if os.name == "nt" else "yt-dlp"
        dest = self.managed_dir / fname
        tmp = self.managed_dir / f"{fname}.part"
        self.log_line.emit(f"Downloading latest standalone yt-dlp to {dest} ...")
        req = urllib.request.Request(
            YTDLP_RELEASE_URL,
            headers={"User-Agent": HTTP_USER_AGENT},
        )
        with (
            urllib.request.urlopen(req, timeout=DOWNLOAD_URL_TIMEOUT_SECS) as resp,
            open(tmp, "wb") as fh,
        ):
            while chunk := resp.read(65536):
                fh.write(chunk)
        tmp.replace(dest)
        if os.name != "nt":
            dest.chmod(0o755)
        ver = query_tool_version(str(dest), "--version")
        msg = f"Installed standalone yt-dlp ({ver})" if ver else "Installed standalone yt-dlp."
        self.log_line.emit(msg)
        return True, msg

    def run(self) -> None:
        try:
            if not self.ytdlp_exe:
                ok, msg = self._download_standalone_release()
                self.finished_update.emit(ok, msg)
                return
            cmd = [self.ytdlp_exe, "-U"]
            self.log_line.emit(f"$ {' '.join(cmd)}")
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creation_flags(),
                env=subprocess_env(),
            )
            assert proc.stdout is not None
            lines = [raw.strip() for raw in proc.stdout if raw.strip()]
            for line in lines:
                self.log_line.emit(line)
            code = proc.wait()
            combined = "\n".join(lines).lower()
            if "installed yt-dlp with pip" in combined or "use that to update" in combined:
                self.log_line.emit(
                    "Detected pip-installed yt-dlp; downloading official standalone yt-dlp instead..."
                )
                ok, msg = self._download_standalone_release()
                self.finished_update.emit(ok, msg)
                return
            summary = lines[-1] if lines else ("Updated." if code == 0 else f"Exit code {code}")
            self.finished_update.emit(code == 0, summary)
        except (OSError, subprocess.SubprocessError, urllib.error.URLError) as exc:
            self.finished_update.emit(False, str(exc))


class ThumbnailLoader(QThread):
    """Fetches thumbnail image bytes asynchronously with request_id guard."""

    loaded = Signal(int, bytes)

    def __init__(self, request_id: int, url: str, parent=None) -> None:
        super().__init__(parent)
        self.request_id = request_id
        self.url = url

    def run(self) -> None:
        if not self.url:
            return
        try:
            req = urllib.request.Request(self.url, headers={"User-Agent": HTTP_USER_AGENT})
            with urllib.request.urlopen(req, timeout=THUMBNAIL_TIMEOUT_SECS) as resp:
                data = resp.read()
                if data:
                    self.loaded.emit(self.request_id, data)
        except (OSError, urllib.error.URLError) as exc:
            logger.debug("Thumbnail download failed for %s: %s", self.url, exc)


class ToolProbeWorker(QThread):
    """Probes yt-dlp, ffmpeg, and aria2c paths and versions off the UI thread."""

    probed = Signal(object)  # dict[str, tuple[str, str]]

    def __init__(self, ytdlp: str, ffmpeg: str, aria2c: str, parent=None) -> None:
        super().__init__(parent)
        self.ytdlp = ytdlp
        self.ffmpeg = ffmpeg
        self.aria2c = aria2c

    def run(self) -> None:
        results = {
            "ytdlp": (self.ytdlp, query_tool_version(self.ytdlp, "--version")),
            "ffmpeg": (self.ffmpeg, query_tool_version(self.ffmpeg, "-version")),
            "aria2c": (self.aria2c, ""),
        }
        self.probed.emit(results)


class FirefoxProbeWorker(QThread):
    """Probes curl_cffi impersonation support and Firefox cookie DB lock state."""

    probed = Signal(object)  # FirefoxEnvStatus

    def __init__(self, ytdlp_exe: str, parent=None) -> None:
        super().__init__(parent)
        self.ytdlp_exe = ytdlp_exe

    def run(self) -> None:
        self.probed.emit(probe_firefox_env(self.ytdlp_exe))
