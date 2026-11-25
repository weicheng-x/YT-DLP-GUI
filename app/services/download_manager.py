"""Concurrent download queue manager coordinating multiple DownloadWorkers."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from app.constants import (
    DEFAULT_CONCURRENT_DOWNLOADS,
    MAX_CONCURRENT_DOWNLOADS,
    MIN_CONCURRENT_DOWNLOADS,
)
from app.core.command_builder import build_download_command
from app.core.validation import deduplicate_path
from app.models import DownloadJob, DownloadRequest, ProgressInfo
from app.services.workers import DownloadWorker

_TERMINAL_STATUSES = frozenset({"Done", "Error", "Cancelled"})


@dataclass
class _ToolPaths:
    ytdlp: str
    ffmpeg: str
    aria2c: str


class DownloadManager(QObject):
    """Schedules and executes up to max_concurrent downloads simultaneously."""

    job_added = Signal(object)  # DownloadJob
    job_updated = Signal(object)  # DownloadJob
    job_removed = Signal(str)  # job_id
    active_count_changed = Signal(int, int)  # active_count, queued_count
    log_line = Signal(str)

    def __init__(
        self,
        max_concurrent: int = DEFAULT_CONCURRENT_DOWNLOADS,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._max_concurrent = max(
            MIN_CONCURRENT_DOWNLOADS, min(MAX_CONCURRENT_DOWNLOADS, max_concurrent)
        )
        self._seq = 0
        self._jobs: dict[str, DownloadJob] = {}
        self._job_tools: dict[str, _ToolPaths] = {}
        self._queue: deque[str] = deque()
        self._active_workers: dict[str, DownloadWorker] = {}

        self._ticker = QTimer(self)
        self._ticker.setInterval(1000)
        self._ticker.timeout.connect(self._tick_elapsed)

    @property
    def max_concurrent(self) -> int:
        return self._max_concurrent

    def set_max_concurrent(self, limit: int) -> None:
        self._max_concurrent = max(
            MIN_CONCURRENT_DOWNLOADS, min(MAX_CONCURRENT_DOWNLOADS, limit)
        )
        self._pump_queue()

    def jobs_list(self) -> list[DownloadJob]:
        return list(self._jobs.values())

    def get_job(self, job_id: str) -> DownloadJob | None:
        return self._jobs.get(job_id)

    def has_active_jobs(self) -> bool:
        return bool(self._active_workers) or bool(self._queue)

    def _reserved_output_paths(self) -> set[Path]:
        reserved: set[Path] = set()
        for job in self._jobs.values():
            if job.status not in _TERMINAL_STATUSES:
                p = Path(job.request.output_path)
                if p.suffix:
                    reserved.add(p)
        return reserved

    def enqueue(
        self,
        request: DownloadRequest,
        title: str,
        format_summary: str,
        ytdlp_exe: str,
        ffmpeg_exe: str = "",
        aria2c_exe: str = "",
    ) -> DownloadJob:
        """Create a DownloadJob, deduplicate file targets, and start if a slot is free."""
        self._seq += 1
        job_id = f"job-{self._seq}"

        out_path = Path(request.output_path)
        if out_path.suffix:
            reserved = self._reserved_output_paths()
            if (not request.force_overwrite) or (out_path.resolve() in {p.resolve() for p in reserved}):
                deduped = deduplicate_path(out_path, reserved=reserved)
                request.output_path = str(deduped)

        downloader_name = "aria2c" if (request.use_aria2c and aria2c_exe) else "Native"
        job = DownloadJob(
            job_id=job_id,
            request=request,
            title=title or request.title_hint or request.url,
            format_summary=format_summary,
            status="Queued",
            progress=ProgressInfo(downloader=downloader_name, status="Queued"),
            final_output_path=request.output_path,
        )
        self._jobs[job_id] = job
        self._job_tools[job_id] = _ToolPaths(ytdlp=ytdlp_exe, ffmpeg=ffmpeg_exe, aria2c=aria2c_exe)
        self._queue.append(job_id)
        self.job_added.emit(job)
        self._pump_queue()
        return job

    def retry_job(
        self,
        job_id: str,
        ytdlp_exe: str,
        ffmpeg_exe: str = "",
        aria2c_exe: str = "",
    ) -> bool:
        """Re-queue a failed or cancelled job."""
        job = self._jobs.get(job_id)
        if job is None or job.status not in ("Error", "Cancelled"):
            return False
        downloader_name = "aria2c" if (job.request.use_aria2c and aria2c_exe) else "Native"
        job.status = "Queued"
        job.elapsed_secs = 0
        job.error_message = ""
        job.progress = ProgressInfo(downloader=downloader_name, status="Queued")
        self._job_tools[job_id] = _ToolPaths(ytdlp=ytdlp_exe, ffmpeg=ffmpeg_exe, aria2c=aria2c_exe)
        self._queue.append(job_id)
        self.job_updated.emit(job)
        self._pump_queue()
        return True

    def cancel_job(self, job_id: str) -> None:
        """Cancel a queued or active download job."""
        if job_id in self._queue:
            self._queue.remove(job_id)
            job = self._jobs.get(job_id)
            if job:
                job.status = "Cancelled"
                job.progress.status = "Cancelled"
                self.job_updated.emit(job)
            self._emit_counts()
            return
        worker = self._active_workers.get(job_id)
        if worker:
            worker.cancel()

    def cancel_all(self) -> None:
        """Cancel all queued and running downloads."""
        for jid in list(self._queue):
            self.cancel_job(jid)
        for worker in list(self._active_workers.values()):
            worker.cancel()

    def remove_job(self, job_id: str) -> None:
        """Remove a non-active job from the queue list."""
        if job_id in self._active_workers:
            return
        if job_id in self._queue:
            self._queue.remove(job_id)
        if job_id in self._jobs:
            self._jobs.pop(job_id, None)
            self._job_tools.pop(job_id, None)
            self.job_removed.emit(job_id)
            self._emit_counts()

    def clear_finished(self) -> None:
        """Remove all Done, Error, and Cancelled jobs."""
        finished_ids = [
            jid for jid, job in self._jobs.items() if job.status in _TERMINAL_STATUSES
        ]
        for jid in finished_ids:
            self._jobs.pop(jid, None)
            self._job_tools.pop(jid, None)
            self.job_removed.emit(jid)
        self._emit_counts()

    def shutdown(self) -> None:
        """Cancel all active workers and wait briefly on application exit."""
        self.cancel_all()
        self._ticker.stop()
        for worker in list(self._active_workers.values()):
            if worker.isRunning():
                worker.wait(2000)

    def _pump_queue(self) -> None:
        while self._queue and len(self._active_workers) < self._max_concurrent:
            job_id = self._queue.popleft()
            self._start_job(job_id)
        if self._active_workers and not self._ticker.isActive():
            self._ticker.start()
        elif not self._active_workers and self._ticker.isActive():
            self._ticker.stop()
        self._emit_counts()

    def _start_job(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        tools = self._job_tools.get(job_id)
        if not job or not tools:
            return
        use_aria2c = job.request.use_aria2c and bool(tools.aria2c)
        dl_name = "aria2c" if use_aria2c else "Native"
        cmd = build_download_command(
            tools.ytdlp,
            job.request,
            ffmpeg_exe=tools.ffmpeg,
            aria2c_exe=tools.aria2c,
        )
        job.status = "Starting..."
        job.progress = ProgressInfo(downloader=dl_name, status="Starting...")
        self.job_updated.emit(job)

        worker = DownloadWorker(job_id, cmd, downloader_name=dl_name, parent=self)
        worker.progress_updated.connect(self._on_worker_progress)
        worker.destination_detected.connect(self._on_worker_destination)
        worker.log_line.connect(self.log_line)
        worker.finished_download.connect(self._on_worker_finished)
        self._active_workers[job_id] = worker
        worker.start()

    def _on_worker_progress(self, job_id: str, progress: ProgressInfo) -> None:
        job = self._jobs.get(job_id)
        if not job:
            return
        job.progress = progress
        if progress.status not in _TERMINAL_STATUSES:
            job.status = progress.status
        self.job_updated.emit(job)

    def _on_worker_destination(self, job_id: str, path: str) -> None:
        job = self._jobs.get(job_id)
        if not job:
            return
        job.final_output_path = path
        self.job_updated.emit(job)

    def _on_worker_finished(self, job_id: str, ok: bool, message: str) -> None:
        self._active_workers.pop(job_id, None)
        job = self._jobs.get(job_id)
        if job:
            if ok:
                job.status = "Done"
                job.progress.status = "Done"
                job.progress.percent = 100.0
            elif "cancel" in message.lower():
                job.status = "Cancelled"
                job.progress.status = "Cancelled"
            else:
                job.status = "Error"
                job.progress.status = "Error"
                job.error_message = message
            self.job_updated.emit(job)
        self._pump_queue()

    def _tick_elapsed(self) -> None:
        for job_id in list(self._active_workers.keys()):
            job = self._jobs.get(job_id)
            if job:
                job.elapsed_secs += 1
                self.job_updated.emit(job)

    def _emit_counts(self) -> None:
        self.active_count_changed.emit(len(self._active_workers), len(self._queue))
