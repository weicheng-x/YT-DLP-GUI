"""Tests for AppConfig persistence/PII-free defaults and DownloadManager queue limits."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from app.config import AppConfig
from app.core.planner import Tools
from app.models import DownloadRequest, JobResult, JobState
from app.services.download_manager import DownloadManager


def test_app_config_default_output_dir_is_empty_and_resolves_dynamically(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    with patch.object(AppConfig, "config_file_path", return_value=cfg_path):
        cfg = AppConfig()
        assert cfg.default_output_dir == ""
        assert Path(cfg.resolved_output_dir()).name
        cfg.save()
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert raw["default_output_dir"] == ""
        loaded = AppConfig.load()
        assert loaded.default_output_dir == ""
        assert loaded.temp_dir == ""
        assert loaded.use_temp_dir is True
        assert Path(loaded.resolved_temp_dir()).name == "yt-dlp-gui"
        assert loaded.concurrent_fragments == 8
        assert loaded.preferred_sub_langs == "auto"
        assert loaded.caption_mode == "windows"


def test_app_config_migrates_legacy_en_only_sub_langs_once(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(
        json.dumps({"preferred_sub_langs": "en.*,en"}),
        encoding="utf-8",
    )
    with patch.object(AppConfig, "config_file_path", return_value=cfg_path):
        migrated = AppConfig.load()
        assert migrated.preferred_sub_langs == "all,-live_chat"
        assert migrated.config_version == 3

    cfg_path.write_text(
        json.dumps({"config_version": 2, "preferred_sub_langs": "en.*,en"}),
        encoding="utf-8",
    )
    with patch.object(AppConfig, "config_file_path", return_value=cfg_path):
        preserved = AppConfig.load()
        assert preserved.preferred_sub_langs == "en.*,en"


def test_app_config_handles_corrupted_json(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text("{broken json", encoding="utf-8")
    with patch.object(AppConfig, "config_file_path", return_value=cfg_path):
        loaded = AppConfig.load()
        assert isinstance(loaded, AppConfig)


def test_private_options_in_old_defaults_require_review_and_are_not_resaved() -> None:
    path = AppConfig.config_file_path()
    path.parent.mkdir()
    path.write_text(json.dumps({"config_version": 3, "extra_args": '"--password" secret'}))
    cfg = AppConfig.load()
    assert cfg.review_imported_args
    assert cfg.save()
    assert json.loads(path.read_text())["extra_args"] == ""


def test_download_manager_concurrency_deduplication_and_cancel(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    assert app is not None

    manager = DownloadManager(max_concurrent=1)
    started_jobs: list[str] = []

    def fake_start(job_id: str) -> None:
        job = manager.get_job(job_id)
        assert job is not None
        job.status = JobState.RUNNING
        job.attempt += 1
        job.progress.status = "Downloading (0.0%)"
        manager._active_workers[job_id] = None  # type: ignore[assignment]
        started_jobs.append(job_id)
        manager.job_updated.emit(job)

    with patch.object(manager, "_start_job", side_effect=fake_start):
        req1 = DownloadRequest(
            url="https://example.com/1",
            output_path=str(tmp_path / "same.mkv"),
        )
        req2 = DownloadRequest(
            url="https://example.com/2",
            output_path=str(tmp_path / "same.mkv"),
        )
        tools = Tools("yt-dlp", "ffmpeg", "ffprobe", "aria2c")
        job1 = manager.submit(req1, "Video 1", tools)
        job2 = manager.submit(req2, "Video 2", tools)
        assert manager._job_tools[job2.job_id] == tools

        # Slot 1 active, slot 2 queued
        assert started_jobs == [job1.job_id]
        assert job1.status == JobState.RUNNING
        assert job1.progress.status == "Downloading (0.0%)"
        assert job2.status == "Queued"
        # Concurrent target deduplication must rename job2's file path
        assert Path(job2.request.output_path) == tmp_path / "same (1).mkv"

        # Cancel queued job2
        manager.cancel_job(job2.job_id)
        assert job2.status == "Cancelled"
        assert manager.retry(job2.job_id, tools) is True
        assert job2.status == "Queued"

        # Finish job1 -> job2 should immediately start
        manager._complete_attempt(job1.job_id, job1.attempt, JobResult(JobState.DONE, "Done"))
        assert job1.status == "Done"
        assert started_jobs == [job1.job_id, job2.job_id]
