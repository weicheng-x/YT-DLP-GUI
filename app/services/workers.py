"""Small Qt adapters for independent operations. Results are read on QThread.finished."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QThread, Signal

from app.constants import HTTP_USER_AGENT, THUMBNAIL_TIMEOUT_SECS
from app.core.format_parser import parse_video_info
from app.core.media import TextTrack, text_tracks
from app.core.planner import Tools
from app.core.validation import redact_text
from app.models import DownloadRequest, JobResult, JobState, VideoInfo
from app.services.execution import MediaOperation, probe_file
from app.services.firefox_env import probe_firefox_env
from app.services.process_utils import Cancelled, ProcessControl, query_tool_version
from app.services.updater import install_release


class OperationWorker(QThread):
    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.control = ProcessControl()
        self.error = ""

    def cancel(self) -> None:
        self.control.cancel()


class AnalyzeWorker(OperationWorker):
    def __init__(
        self,
        cmd: list[str],
        url: str,
        parent: QObject | None = None,
        *,
        generation: int = 0,
        captured: bool = False,
    ) -> None:
        super().__init__(parent)
        self.cmd = cmd
        self.url = url
        self.generation = generation
        self.captured = captured
        self.info: VideoInfo | None = None

    def run(self) -> None:
        try:
            raw = self.control.run(self.cmd, timeout=120, private_link=self.captured)
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise TypeError("No video metadata was returned.")
            info = parse_video_info(self.url, data)
            if not (
                info.video_formats or info.audio_formats or info.subtitles or info.raw_json.get("url")
            ):
                raise ValueError("No playable streams or subtitles were found.")
            self.info = info
            # A full extractor response contains expiring links and can be many MB.
            self.info.raw_json = {"id": self.info.raw_json.get("id")}
            if self.captured:
                self.info.raw_json = {}
                self.info.thumbnail_url = ""
        except Cancelled:
            self.error = "Analysis cancelled."
        except FileNotFoundError:
            self.error = "Select yt-dlp in Settings → Tools."
        except json.JSONDecodeError:
            self.error = "yt-dlp returned unreadable video details. Check for a tool update."
        except (
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
            IndexError,
        ) as exc:
            self.error = (
                "The captured stream could not be opened. Play the video in Firefox and capture again."
                if self.captured
                else redact_text(str(exc)) or "No video details were found."
            )
        finally:
            self.cmd = []
            self.url = ""


class DownloadWorker(OperationWorker):
    progress_updated = Signal(str, int, object)
    conflict = Signal(object)
    log_line = Signal(str)

    def __init__(
        self, job_id: str, attempt: int, request: DownloadRequest, tools: Tools, parent: QObject
    ) -> None:
        super().__init__(parent)
        self.job_id = job_id
        self.attempt = attempt
        self.request: DownloadRequest | None = request
        self.tools = tools
        self.result = JobResult(JobState.FAILED, "The worker stopped before saving a file.")

    def run(self) -> None:
        assert self.request is not None
        op = MediaOperation(
            self.request,
            self.tools,
            self.control,
            lambda p: self.progress_updated.emit(self.job_id, self.attempt, p),
            self.log_line.emit,
            self.conflict.emit,
        )
        self.result = op.run()
        self.request = None


class TrackProbeWorker(OperationWorker):
    def __init__(self, ffprobe: str, source: Path, parent: QObject) -> None:
        super().__init__(parent)
        self.source = source
        self.ffprobe = ffprobe
        self.tracks: list[TextTrack] = []

    def run(self) -> None:
        try:
            data = probe_file(self.ffprobe, self.source, self.control)
            if not any(
                s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
                for s in data["streams"]
            ):
                raise ValueError("Select a file with video.")
            self.tracks = text_tracks(data)
        except Cancelled:
            pass
        except (
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
            IndexError,
        ) as exc:
            self.error = redact_text(str(exc)) or "Could not read the video."


class UpdateWorker(OperationWorker):
    def __init__(self, managed_dir: Path, parent: QObject) -> None:
        super().__init__(parent)
        self.managed_dir = managed_dir
        self.path = ""
        self.version = ""

    def run(self) -> None:
        try:
            path, self.version = install_release(self.managed_dir, self.control)
            self.path = str(path)
        except Cancelled:
            self.error = "Update cancelled."
        except (
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
            IndexError,
        ) as exc:
            self.error = redact_text(str(exc)) or "Could not install yt-dlp."


class ThumbnailLoader(OperationWorker):
    """Limit the preview size and keep request URLs out of diagnostics."""

    loaded = Signal(int, bytes)
    MAX_BYTES = 5 * 1024 * 1024

    def __init__(self, request_id: int, url: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.request_id = request_id
        self.url = url

    def run(self) -> None:
        try:
            self.control.check()
            if urlsplit(self.url).scheme not in ("http", "https"):
                return
            req = urllib.request.Request(self.url, headers={"User-Agent": HTTP_USER_AGENT})
            with urllib.request.urlopen(req, timeout=THUMBNAIL_TIMEOUT_SECS) as response:
                if not response.headers.get_content_type().startswith("image/"):
                    return
                buf = bytearray()
                while chunk := response.read(65536):
                    self.control.check()
                    buf.extend(chunk)
                    if len(buf) > self.MAX_BYTES:
                        return
                if buf:
                    self.loaded.emit(self.request_id, bytes(buf))
        except (Cancelled, OSError, ValueError):
            pass
        finally:
            self.url = ""


class ToolProbeWorker(OperationWorker):
    probed = Signal(object)

    def __init__(self, tools: Tools, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.tools = tools

    def run(self) -> None:
        results = {}
        for key in ("ytdlp", "ffmpeg", "ffprobe", "aria2c"):
            if self.control.stopped.is_set():
                return
            exe = getattr(self.tools, key)
            arg = "-version" if key in ("ffmpeg", "ffprobe") else "--version"
            results[key] = (exe, query_tool_version(exe, arg, name=key))
        self.probed.emit(results)


class FirefoxProbeWorker(OperationWorker):
    probed = Signal(object)

    def __init__(self, ytdlp_exe: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.ytdlp_exe = ytdlp_exe

    def run(self) -> None:
        if not self.control.stopped.is_set():
            self.probed.emit(probe_firefox_env(self.ytdlp_exe))
