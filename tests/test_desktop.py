"""Native Qt lifecycle, draft and rendering contracts. No browser or network access."""

from __future__ import annotations

import json
import threading
import time
from unittest.mock import patch

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QThread
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox, QStyleOptionViewItem

from app.config import AppConfig
from app.core.planner import Tools
from app.core.validation import split_links
from app.models import (
    AudioFormat,
    DownloadJob,
    DownloadRequest,
    JobResult,
    JobState,
    ProgressInfo,
    SubtitleFormat,
    VideoFormat,
    VideoInfo,
)
from app.services.output import Conflict
from app.services.process_utils import ProcessControl
from app.ui.batch_dialog import BatchAddDialog
from app.ui.main_window import MainWindow
from app.ui.queue_model import FIRST_BASELINE, ROW_HEIGHT, SECOND_BASELINE, action_rects

URL = "https://watch.example.org/test"


def settle(qapp, until=lambda: True):
    limit = time.monotonic() + 5
    while True:
        qapp.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if until():
            return
        assert time.monotonic() < limit, "The queued operation did not finish"
        QTest.qWait(10)


@pytest.fixture
def window(qapp, tmp_path):
    cfg = AppConfig(default_output_dir=str(tmp_path), use_temp_dir=False, preferred_sub_langs="ja")
    with (
        patch.object(AppConfig, "resolved_ytdlp", return_value="yt-dlp"),
        patch.object(AppConfig, "resolved_ffmpeg", return_value="ffmpeg"),
        patch.object(AppConfig, "resolved_ffprobe", return_value="ffprobe"),
    ):
        w = MainWindow(cfg, probe=False)
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        w.show()
        settle(qapp)
        yield w
        w.download_manager.cancel_all()
        w.main_tab.source.cancel()
        settle(qapp, lambda: not w.download_manager.has_active_jobs())
        w.close()
        settle(qapp, lambda: not w.isVisible())
        w.deleteLater()
        settle(qapp)


@pytest.fixture
def info():
    return VideoInfo(
        url=URL,
        title="A trip by ferry",
        uploader="Cam",
        duration=180.0,
        video_formats=[VideoFormat("v", "mp4", 1920, 1080), VideoFormat("sm", "mp4", 1280, 720)],
        audio_formats=[AudioFormat("a", "m4a", abr=128)],
        subtitles=[
            SubtitleFormat("en", "English", "vtt"),
            SubtitleFormat("ja", "Japanese", "vtt"),
            SubtitleFormat("en", "English", "vtt", True),
        ],
    )


def ready(window, info):
    main = window.main_tab
    main.url.setText(info.url)
    main.source.info = info
    main.source.metadata.emit(info, None)
    main.source.status.emit("ready", "")
    return main.editor


@pytest.mark.parametrize("width,height", [(780, 500), (860, 560), (1024, 660), (1180, 660)])
def test_captions_quality_and_primary_controls_fit(window, qapp, info, width, height):
    window.resize(width, height)
    editor = ready(window, info)
    for _ in range(5):
        settle(qapp)
    assert editor.submit.isEnabled()
    assert editor.options().subtitle.lang == "ja"
    assert editor.left_scroll.verticalScrollBar().maximum() == 0
    assert editor.summary_scroll.verticalScrollBar().maximum() == 0
    assert editor.toggle.isVisible() and editor.submit.isVisible()
    editor.quality.choose("720")
    req = editor.request(URL)
    assert req.video_format_id == "sm" and req.audio_format_id == "a"
    editor.mode.choose("audio")
    assert editor.captions.value() == "off" and not editor.captions.isEnabled()
    assert editor.request(URL).captions == "off"
    editor.mode.choose("subtitle")
    assert editor.captions.value() == "separate"
    assert editor.quality.currentText() == "SRT text"
    editor.mode.choose("combined")
    assert editor.captions.value() == "windows"


def test_sponsor_warning_keeps_single_and_batch_downloads_enabled(window, qapp, info):
    window.resize(780, 500)
    editor = ready(window, info)
    editor.captions.choose("separate")
    controls = window.options_tab.controls
    controls["sponsorblock_remove"].setChecked(True)
    settle(qapp)
    assert editor.note.isVisible() and "SponsorBlock" in editor.note.text()
    assert editor.submit.isEnabled() and not editor.problem.isVisible()
    with patch.object(window.download_manager, "submit") as submit:
        editor.submit.click()
        req = submit.call_args.args[0]
        assert req.captions == "separate" and req.sponsorblock_remove
    editor.captions.choose("windows")
    assert not editor.note.isVisible()
    editor.sidecar.setChecked(True)
    assert editor.note.isVisible() and editor.submit.isEnabled()
    controls["fast_postprocess"].setChecked(True)
    assert not editor.note.isVisible()
    controls["fast_postprocess"].setChecked(False)

    dlg = BatchAddDialog(window.config, URL + "\n" + URL + "2", window)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dlg.show()
    dlg.next.click()
    dlg.editor.captions.choose("external")
    settle(qapp)
    assert dlg.editor.note.isVisible() and "SponsorBlock" in dlg.editor.note.text()
    assert dlg.editor.submit.isEnabled() and not dlg.editor.problem.isVisible()
    dlg.editor.submit.click()
    assert len(dlg.requests) == 2
    assert all(r.captions == "external" and r.sponsorblock_remove for r in dlg.requests)
    dlg.deleteLater()
    settle(qapp)


def test_two_ways_to_resolve_custom_options_preserve_other_flags(window, info):
    editor = ready(window, info)
    editor.toggle.click()
    raw = "--retries 4 --remux-video mp4 --socket-timeout 12"
    editor.advanced.extra.setText(raw)
    assert not editor.submit.isEnabled()
    editor.advanced.keep.click()
    assert editor.submit.isEnabled() and editor.options().captions == "windows"
    assert editor.advanced.extra.text() == "--retries 4 --socket-timeout 12"
    editor.advanced.extra.setText(raw)
    editor.advanced.use.click()
    req = editor.request(URL)
    assert req.container_format == "mp4" and req.captions == "separate"
    assert req.arguments == ("--retries", "4", "--socket-timeout", "12")
    assert window.config.extra_args == ""
    editor.advanced.extra.setText("-f best")
    assert not editor.submit.isEnabled()
    editor.advanced.use.click()
    assert editor.submit.isEnabled() and not editor.quality.isEnabled()
    assert editor.request(URL).custom_format
    editor.advanced.extra.clear()
    assert editor.quality.isEnabled() and not editor.request(URL).custom_format


def test_analyze_preserves_custom_language_filter_until_an_exact_track_is_chosen(window, info):
    window.options_tab.controls["preferred_sub_langs"].setEditText("all,-en")
    editor = ready(window, info)
    editor.mode.choose("subtitle")
    request = editor.request(URL)
    assert request.preferred_sub_langs == "all,-en" and request.subtitle is None
    assert editor.submit.isEnabled()
    editor.language.choose(info.subtitles[0])
    assert editor.request(URL).subtitle == info.subtitles[0]
    window.options_tab.controls["preferred_sub_langs"].setEditText("all,-.*")
    assert not editor.submit.isEnabled()
    assert "matching subtitle" in editor.problem.text()


def test_same_url_late_analysis_is_ignored_and_released(window, qapp, monkeypatch):
    main = window.main_tab
    gate = threading.Event()
    started = threading.Event()

    def fake_run(*args, **kwargs):
        older = not started.is_set()
        if older:
            started.set()
            gate.wait(4)
        return json.dumps({"title": "old" if older else "new", "duration": 10, "url": URL})

    monkeypatch.setattr(ProcessControl, "run", fake_run)
    main.url.setText(URL)
    main.source.analyze()
    try:
        settle(qapp, started.is_set)
        main.url.setText(URL + "2")
        main.url.setText(URL)
        main.source.analyze()
        settle(qapp, lambda: bool(main.source.info))
        assert main.title.full == "new"
    finally:
        gate.set()
    settle(qapp, lambda: not window.findChildren(QThread))
    assert main.title.full == "new" and main.editor.info.title == "new"
    main.url.clear()
    assert not main.editor.info and not main.media.isVisible() and not main.editor.submit.isEnabled()


def test_batch_editor_uses_one_plan_and_deduplicates_links(window, qapp):
    text = URL + "\n" + URL + " " + URL + "2\njunk"
    assert split_links(text) == ([URL, URL + "2"], 1, 1)
    dlg = BatchAddDialog(window.config, text, window)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dlg.show()
    dlg.next.click()
    dlg.editor.mode.choose("audio")
    assert dlg.editor.quality.value() == "best"
    assert dlg.editor.captions.value() == "off"
    dlg.editor.advanced.extra.setText("--retries 8")
    dlg.editor.submit.click()
    assert len(dlg.requests) == 2 and all(
        r.mode == "audio" and r.arguments == ("--retries", "8") for r in dlg.requests
    )
    assert window.config.extra_args == ""
    dlg.deleteLater()
    settle(qapp)


def test_clipboard_offer_preserves_current_draft(window, qapp):
    main = window.main_tab
    main.url.setText(URL)
    window.config.monitor_clipboard = True
    window.config.auto_analyze_clipboard = True
    with patch("app.ui.main_window.QApplication.clipboard") as clipboard:
        clipboard.return_value.text.return_value = URL + "2"
        window._clipboard_changed()
        assert main.url.text() == URL and main.paste.isVisible()
        window.config.monitor_clipboard = False
        clipboard.reset_mock()
        window._clipboard_changed()
        clipboard.assert_not_called()


def test_quick_download_replacing_link_drops_private_options_and_clip(window):
    main = window.main_tab
    window.config.extra_args = "--retries 3"
    main.url.setText(URL)
    advanced = main.editor.advanced
    advanced.extra.setText('"--add-header" "X-Example: secret"')
    advanced.clip.setChecked(True)
    advanced.start.setText("10")
    advanced.thumbnail.setChecked(True)
    main.url.setText("  " + URL + " ")
    assert main.editor.request(URL).clip_enabled
    assert advanced.save.isHidden()
    main.url.setText("https://another.example.net/watch")
    req = main.editor.request(main.source.page)
    assert req.arguments == ("--retries", "3")
    assert not req.clip_enabled and not req.clip_start and not req.download_thumbnail


def test_activity_hides_private_options_and_preserves_ordinary_messages(window):
    tab = window.options_tab
    tab.append_log('ERROR: "--twofactor" secret')
    tab.append_log("Downloading 2 files")
    tab._flush()
    text = tab.log_view.toPlainText()
    assert "secret" not in text and "Downloading 2 files" in text


def test_replace_dialog_discloses_all_conflicting_files(window, tmp_path, monkeypatch):
    paths = tuple(tmp_path / f"Episode.{n}.srt" for n in range(8))
    conflict = Conflict(paths)

    def inspect(dialog):
        assert "8 files" in dialog.text() and "2 more" in dialog.informativeText()
        assert dialog.detailedText().splitlines() == list(map(str, paths))
        assert "Replace all 8" in [b.text() for b in dialog.buttons()]
        assert dialog.defaultButton().text() == "Keep both"
        dialog.defaultButton().click()

    monkeypatch.setattr(QMessageBox, "exec", inspect)
    window._conflict(conflict)
    assert conflict.resolved.is_set() and conflict.answer == "keep"


def test_download_worker_lifecycle_and_double_delivery(window, qapp, monkeypatch):
    manager = window.download_manager
    monkeypatch.setattr(
        "app.services.execution.MediaOperation.run",
        lambda op: JobResult(JobState.DONE, "Done", ("one.mkv",)),
    )
    tools = Tools.resolve(window.config)
    job = manager.submit(DownloadRequest(URL, "folder"), "Item", tools)
    settle(qapp, lambda: not manager.has_active_jobs())
    assert job.status == JobState.DONE and job.artifacts == ("one.mkv",)
    manager._complete_attempt(job.job_id, job.attempt, JobResult(JobState.FAILED, "old"))
    assert job.status == JobState.DONE and not manager.findChildren(QThread)
    assert manager.retry(job.job_id, tools) is False


class RecordingPainter(QPainter):
    """Inspect calls made by the production delegate during an actual paint."""

    def __init__(self, image):
        super().__init__(image)
        self.lines = []
        self.buttons = []

    def drawText(self, *args):
        if isinstance(args[0], int):
            self.lines.append(args)
        else:
            self.buttons.append(args[0])
        return super().drawText(*args)


@pytest.mark.parametrize("width,height", [(780, 500), (860, 560), (1024, 660), (1180, 660)])
def test_queue_all_statuses_share_baselines_and_button_columns(window, qapp, width, height):
    window.resize(width, height)
    window.tabs.setCurrentIndex(1)
    tab = window.downloads_tab
    for n, state in enumerate(JobState):
        job = DownloadJob(
            str(n),
            DownloadRequest(URL, "file.mkv"),
            "Title " + str(n) + " long" * 100,
            "1080p · 日本語 · Video + Audio",
            status=state,
            error_message="Folder unavailable",
        )
        job.progress = ProgressInfo(
            status="Downloading (64.0%)",
            stream_stage="Audio",
            speed_bytes=50000,
            percent=64,
            total_bytes=100000000,
        )
        tab._add(job)
    tab._counts()
    settle(qapp)
    table = tab.table
    assert table.horizontalScrollBar().maximum() == 0
    image = QImage(width, ROW_HEIGHT * len(JobState), QImage.Format.Format_ARGB32)
    painter = RecordingPainter(image)
    try:
        positions = []
        for i in range(len(JobState)):
            cells = []
            for c in range(3):
                index = tab.model.index(i, c)
                option = QStyleOptionViewItem()
                option.rect = rect = table.visualRect(index)
                option.font = table.font()
                painter.lines.clear()
                painter.buttons.clear()
                table.itemDelegate().paint(painter, option, index)
                if c < 2:
                    first, second = painter.lines
                    assert first[0] == second[0]
                    assert (first[1] - rect.top(), second[1] - rect.top()) == (
                        FIRST_BASELINE,
                        SECOND_BASELINE,
                    )
                    assert first[2].count("%") <= 1
                    cells.extend((first[0], second[0]))
                else:
                    assert tuple(painter.buttons) == action_rects(rect)
                    assert painter.buttons[-1].right() < table.viewport().width()
                    cells.extend(b.left() for b in painter.buttons)
            positions.append(tuple(cells))
        assert len(set(positions)) == 1
    finally:
        painter.end()


def test_queue_bulk_actions_retry_only_failed_and_discard_private_links(window, qapp, monkeypatch):
    tools = Tools.resolve(window.config)
    manager = window.download_manager
    states = iter(
        [JobState.DONE, JobState.CANCELLED, JobState.FAILED, JobState.WARNING, JobState.FAILED]
    )
    manager.set_max_concurrent(1)
    monkeypatch.setattr(
        "app.services.execution.MediaOperation.run", lambda _: JobResult(next(states), "Result")
    )
    jobs = [manager.submit(DownloadRequest(URL, "folder"), str(n), tools) for n in range(4)]
    private = manager.submit(
        DownloadRequest(
            URL + "?token=abc",
            "folder",
            captured=True,
            source_page=URL,
            extra_args="private",
            custom_referer=URL,
            proxy="private",
        ),
        "captured",
        tools,
    )
    settle(qapp, lambda: not manager.has_active_jobs())
    assert private.status == JobState.FAILED
    req = private.request
    assert not (req.url or req.extra_args or req.custom_referer or req.proxy)
    assert req.source_page == URL
    manager.clear_finished()
    assert manager.jobs_list() == jobs[1:] + [private]
    monkeypatch.setattr(
        "app.services.execution.MediaOperation.run", lambda _: JobResult(JobState.DONE, "Done")
    )
    assert manager.retry_failed(tools) == 1
    job = jobs[2]
    assert job.attempt == 2
    manager._on_worker_progress(job.job_id, 1, ProgressInfo(status="late"))
    assert job.progress.status != "late"
    settle(qapp, lambda: not manager.has_active_jobs())
    assert job.status == JobState.DONE
    assert jobs[1].status == JobState.CANCELLED and jobs[3].status == JobState.WARNING
    assert private.attempt == 1 and not manager.retry(private.job_id, tools)
