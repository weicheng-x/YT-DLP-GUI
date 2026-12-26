"""Own the queue on the GUI thread. Workers only report progress and an attempt result."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from app.constants import (
    DEFAULT_CONCURRENT_DOWNLOADS,
    MAX_CONCURRENT_DOWNLOADS,
    MIN_CONCURRENT_DOWNLOADS,
)
from app.core.planner import Tools, describe
from app.core.validation import redact_text, safe_origin
from app.models import DownloadJob, DownloadRequest, JobResult, JobState, ProgressInfo
from app.services.output import Conflict
from app.services.workers import DownloadWorker


class DownloadManager(QObject):
    job_added = Signal(object)
    job_updated = Signal(object)
    job_removed = Signal(str)
    active_count_changed = Signal(int, int)
    log_line = Signal(str)

    def __init__(
        self, max_concurrent: int = DEFAULT_CONCURRENT_DOWNLOADS, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self._seq = 0
        self._jobs: dict[str, DownloadJob] = {}
        self._job_tools: dict[str, Tools] = {}
        self._queue: deque[str] = deque()
        self._active_workers: dict[str, DownloadWorker] = {}
        self._started: dict[str, float] = {}
        self._closing = False
        self.on_conflict: Callable[[Conflict], None] | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick_elapsed)
        self.set_max_concurrent(max_concurrent)

    @property
    def max_concurrent(self) -> int:
        return self._limit

    def set_max_concurrent(self, limit: int) -> None:
        self._limit = max(MIN_CONCURRENT_DOWNLOADS, min(MAX_CONCURRENT_DOWNLOADS, limit))
        self._pump_queue()

    def jobs_list(self) -> list[DownloadJob]:
        return list(self._jobs.values())

    def get_job(self, job_id: str) -> DownloadJob | None:
        return self._jobs.get(job_id)

    def has_active_jobs(self) -> bool:
        return bool(self._active_workers or self._queue)

    def _reserve(self, req: DownloadRequest) -> DownloadRequest:
        # Deduplicate named in-flight targets without blocking on network drives.
        # Publication also checks the actual names, including every sidecar.
        if req.is_folder or req.collision != "keep":
            return req
        keys = set(self._active_workers).union(self._queue)
        reserved = {
            Path(self._jobs[k].request.output_path).absolute()
            for k in keys
            if not self._jobs[k].request.is_folder
        }
        path = Path(req.output_path)
        target = path
        i = 0
        while target.absolute() in reserved:
            i += 1
            target = path.with_name(f"{path.stem} ({i}){path.suffix}")
        return replace(req, output_path=str(target))

    def submit(self, req: DownloadRequest, title: str, tools: Tools) -> DownloadJob:
        tools.check(req)
        return self.enqueue(
            req, title, describe(req), tools.ytdlp, tools.ffmpeg, tools.aria2c, tools.ffprobe
        )

    def enqueue(
        self,
        request: DownloadRequest,
        title: str,
        format_summary: str,
        ytdlp_exe: str,
        ffmpeg_exe: str = "",
        aria2c_exe: str = "",
        ffprobe_exe: str = "",
    ) -> DownloadJob:
        if self._closing:
            raise ValueError("The queue is shutting down.")
        self._seq += 1
        key = f"job-{self._seq}"
        req = self._reserve(request)
        label = (
            title
            or req.title_hint
            or (Path(req.url).name if req.mode == "copy" else safe_origin(req.source_page or req.url))
        )
        job = DownloadJob(
            key, req, redact_text(label), format_summary, progress=ProgressInfo(status="Queued")
        )
        self._jobs[key] = job
        self._job_tools[key] = Tools(ytdlp_exe, ffmpeg_exe, ffprobe_exe, aria2c_exe)
        self._queue.append(key)
        self.job_added.emit(job)
        self._pump_queue()
        return job

    def retry(self, job_id: str, tools: Tools, folder: str = "") -> bool:
        job = self.get_job(job_id)
        if (
            self._closing
            or not job
            or job.request.captured
            or job.status not in (JobState.FAILED, JobState.CANCELLED)
        ):
            return False
        req = job.request
        if folder:
            dest = Path(folder)
            if not req.is_folder:
                dest /= Path(req.output_path).name
            req = replace(req, output_path=str(dest))
        job.request = self._reserve(req)
        job.status = JobState.QUEUED
        job.elapsed_secs = 0
        job.error_message = job.final_output_path = job.recovery_dir = ""
        job.artifacts = ()
        job.progress = ProgressInfo(status="Queued")
        self._job_tools[job_id] = tools
        self._queue.append(job_id)
        self.job_updated.emit(job)
        self._pump_queue()
        return True

    def retry_job(
        self,
        job_id: str,
        ytdlp_exe: str,
        ffmpeg_exe: str = "",
        aria2c_exe: str = "",
        ffprobe_exe: str = "",
    ) -> bool:
        return self.retry(job_id, Tools(ytdlp_exe, ffmpeg_exe, ffprobe_exe, aria2c_exe))

    def retry_failed(self, tools: Tools) -> int:
        return sum(self.retry(j.job_id, tools) for j in self.jobs_list() if j.status == JobState.FAILED)

    def cancel_job(self, job_id: str) -> None:
        if job_id in self._queue:
            self._queue.remove(job_id)
            self._finish(self._jobs[job_id], JobResult(JobState.CANCELLED, "Cancelled"))
            self._emit_counts()
        elif job_id in self._active_workers:
            job = self._jobs[job_id]
            if job.status != JobState.CANCELLING:
                job.status = JobState.CANCELLING
                self._active_workers[job_id].cancel()
                self.job_updated.emit(job)

    def cancel_all(self) -> None:
        for key in [*self._queue, *self._active_workers]:
            self.cancel_job(key)

    def remove_job(self, job_id: str) -> None:
        job = self.get_job(job_id)
        if job and job.status.terminal:
            del self._jobs[job_id]
            self._job_tools.pop(job_id, None)
            self.job_removed.emit(job_id)

    def clear_finished(self) -> None:
        for job in self.jobs_list():
            if job.status in (JobState.DONE, JobState.SKIPPED):
                self.remove_job(job.job_id)

    def shutdown(self) -> None:
        self._closing = True
        self.cancel_all()

    def _pump_queue(self) -> None:
        while self._queue and len(self._active_workers) < self._limit and not self._closing:
            self._start_job(self._queue.popleft())
        self._emit_counts()

    def _start_job(self, key: str) -> None:
        job = self._jobs[key]
        job.attempt += 1
        job.status = JobState.RUNNING
        job.progress.status = "Starting"
        self._started[key] = time.monotonic()
        worker = DownloadWorker(key, job.attempt, job.request, self._job_tools[key], self)
        self._active_workers[key] = worker
        worker.progress_updated.connect(self._on_worker_progress)
        worker.conflict.connect(self._on_conflict)
        worker.log_line.connect(self.log_line)
        worker.finished.connect(self._on_worker_finished)
        worker.finished.connect(worker.deleteLater)
        self.job_updated.emit(job)
        worker.start()

    @Slot(object)
    def _on_conflict(self, conflict: Conflict) -> None:
        worker = self.sender()
        if (
            self._closing
            or not isinstance(worker, DownloadWorker)
            or worker.control.stopped.is_set()
            or not self.on_conflict
        ):
            conflict.answer = "keep"
            conflict.resolved.set()
            return
        self.on_conflict(conflict)

    @Slot(str, int, object)
    def _on_worker_progress(self, job_id: str, attempt: int, progress: ProgressInfo) -> None:
        job = self.get_job(job_id)
        if job and job.attempt == attempt and job.status == JobState.RUNNING:
            job.progress = progress
            self.job_updated.emit(job)

    @Slot()
    def _on_worker_finished(self) -> None:
        worker = self.sender()
        if isinstance(worker, DownloadWorker) and self._active_workers.get(worker.job_id) is worker:
            self._complete_attempt(worker.job_id, worker.attempt, worker.result)

    def _complete_attempt(self, key: str, attempt: int, result: JobResult) -> None:
        job = self.get_job(key)
        if not job or key not in self._active_workers or attempt != job.attempt:
            return
        self._active_workers.pop(key)
        self._started.pop(key, None)
        self._finish(job, result)
        self._pump_queue()

    def _finish(self, job: DownloadJob, result: JobResult) -> None:
        self._job_tools.pop(job.job_id, None)
        job.status = result.state
        job.artifacts = result.files
        job.final_output_path = result.files[0] if result.files else ""
        job.error_message = (
            result.message
            if result.state in (JobState.WARNING, JobState.FAILED, JobState.SKIPPED)
            else ""
        )
        job.recovery_dir = result.recovery_dir
        job.progress.speed_bytes = 0
        if job.request.captured:
            job.request = replace(
                job.request, url="", custom_referer="", arguments=(), extra_args="", proxy=""
            )
        self.job_updated.emit(job)

    def _tick_elapsed(self) -> None:
        for key, start in list(self._started.items()):
            job = self._jobs[key]
            job.elapsed_secs = int(time.monotonic() - start)
            self.job_updated.emit(job)

    def _emit_counts(self) -> None:
        if self._active_workers and not self._timer.isActive():
            self._timer.start()
        elif not self._active_workers:
            self._timer.stop()
        self.active_count_changed.emit(len(self._active_workers), len(self._queue))
