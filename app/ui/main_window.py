"""Main application window coordinating tabs, workers, and concurrent download queue."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QMenu,
    QMessageBox,
    QTabWidget,
    QToolButton,
)

from app import __version__
from app.config import AppConfig, managed_bin_dir
from app.core.command_builder import build_analyze_command
from app.core.validation import (
    validate_clip_time,
    validate_proxy_url,
    validate_rate_limit,
    validate_url,
)
from app.icons import app_icon
from app.models import DownloadJob, DownloadRequest, VideoInfo
from app.services.download_manager import DownloadManager
from app.services.workers import AnalyzeWorker, ThumbnailLoader, UpdateWorker
from app.ui.advance_tab import AdvanceTab
from app.ui.batch_dialog import BatchAddDialog
from app.ui.downloads_tab import DownloadsTab
from app.ui.main_tab import MainTab
from app.ui.options_tab import OptionsTab


class MainWindow(QMainWindow):
    """Top-level window hosting Main, Downloads, Advance, and Options tabs."""

    def __init__(self) -> None:
        super().__init__()
        self.config = AppConfig.load()
        self.download_manager = DownloadManager(self.config.max_concurrent_downloads, self)
        self._analyze_worker: AnalyzeWorker | None = None
        self._thumb_worker: ThumbnailLoader | None = None
        self._update_worker: UpdateWorker | None = None
        self._analyze_seq = 0
        self._tracked_job_id: str | None = None
        self._last_clipboard_text = ""

        self.setWindowTitle("yt-dlp-gui")
        self.setWindowIcon(app_icon())
        self.resize(self.config.window_width, self.config.window_height)
        self.setMinimumSize(780, 500)

        self._build_ui()
        self._connect_signals()
        self._apply_initial_state()

    def _build_ui(self) -> None:
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)

        self.main_tab = MainTab(
            default_output_dir=self.config.resolved_output_dir(),
            default_container=self.config.default_container,
            filename_template=self.config.filename_template,
        )
        self.downloads_tab = DownloadsTab(self.config.max_concurrent_downloads)
        self.advance_tab = AdvanceTab(self.config)
        self.options_tab = OptionsTab(self.config)

        self.tabs.addTab(self.main_tab, "Main")
        self._downloads_tab_idx = self.tabs.addTab(self.downloads_tab, "Downloads")
        self.tabs.addTab(self.advance_tab, "Advance")
        self.tabs.addTab(self.options_tab, "Options")

        self.tabs.setCornerWidget(self._build_quick_menu(), Qt.Corner.TopRightCorner)
        self.setCentralWidget(self.tabs)

    def _build_quick_menu(self) -> QToolButton:
        quick_btn = QToolButton()
        quick_btn.setText("▾")
        quick_btn.setToolTip("Quick Menu")
        quick_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        quick_btn.setStyleSheet(
            "QToolButton { background: transparent; border: none; color: #CCCCCC; "
            "padding: 4px 10px; font-size: 14px; }"
            "QToolButton:hover { background: #2D2D30; color: #FFFFFF; }"
            "QToolButton::menu-indicator { image: none; }"
        )
        menu = QMenu(quick_btn)
        menu.setStyleSheet(
            "QMenu { background: #252526; color: #E6E6E6; border: 1px solid #454545; }"
            "QMenu::item:selected { background: #094771; }"
        )
        self._act_top = QAction("Always on Top", self, checkable=True)
        self._act_top.setChecked(self.config.always_on_top)
        self._act_top.toggled.connect(self._set_always_on_top)

        act_open_dir = QAction("Open Default Download Folder", self)
        act_open_dir.triggered.connect(self._open_default_folder)
        act_update = QAction("Update yt-dlp", self)
        act_update.triggered.connect(self._start_update_ytdlp)
        act_about = QAction("About YT-DLP-GUI", self)
        act_about.triggered.connect(self._show_about)

        menu.addAction(self._act_top)
        menu.addAction(act_open_dir)
        menu.addSeparator()
        menu.addAction(act_update)
        menu.addAction(act_about)
        quick_btn.setMenu(menu)
        return quick_btn

    def _connect_signals(self) -> None:
        self.main_tab.analyze_requested.connect(self._start_analyze)
        self.main_tab.cancel_analyze_requested.connect(self._cancel_analyze)
        self.main_tab.download_requested.connect(lambda mode: self._enqueue_from_main(mode, switch_focus=False, track_main=True))
        self.main_tab.queue_requested.connect(lambda mode: self._enqueue_from_main(mode, switch_focus=False, track_main=False))
        self.main_tab.clipboard_monitor_toggled.connect(self._on_monitor_from_main)

        self.downloads_tab.batch_add_requested.connect(self._open_batch_dialog)
        self.downloads_tab.max_concurrent_changed.connect(self._on_max_concurrent_changed)
        self.downloads_tab.cancel_job_requested.connect(self.download_manager.cancel_job)
        self.downloads_tab.retry_job_requested.connect(self._retry_job)
        self.downloads_tab.remove_job_requested.connect(self.download_manager.remove_job)
        self.downloads_tab.open_folder_requested.connect(self._open_job_folder)
        self.downloads_tab.cancel_all_requested.connect(self.download_manager.cancel_all)
        self.downloads_tab.retry_failed_requested.connect(self._retry_failed_jobs)
        self.downloads_tab.clear_done_requested.connect(self.download_manager.clear_finished)

        self.download_manager.job_added.connect(self.downloads_tab.add_job)
        self.download_manager.job_updated.connect(self._on_job_updated)
        self.download_manager.job_removed.connect(self.downloads_tab.remove_job)
        self.download_manager.active_count_changed.connect(self._update_downloads_tab_title)
        self.download_manager.log_line.connect(self.options_tab.append_log)

        self.advance_tab.container_changed.connect(self._on_container_changed_from_advance)
        self.advance_tab.settings_changed.connect(self._persist_settings)

        self.options_tab.settings_changed.connect(self._on_options_changed)
        self.options_tab.update_ytdlp_requested.connect(self._start_update_ytdlp)
        self.options_tab.always_on_top_toggled.connect(self._set_always_on_top)
        self.options_tab.clipboard_monitor_toggled.connect(self._on_monitor_from_options)
        self.options_tab.default_container_changed.connect(self._on_container_changed_from_options)

        QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)

    def _apply_initial_state(self) -> None:
        self.main_tab.set_clipboard_monitor_state(self.config.monitor_clipboard)
        if self.config.always_on_top:
            self._set_always_on_top(True)
        self._last_clipboard_text = (QApplication.clipboard().text() or "").strip()

        if not self.config.resolved_ytdlp():
            self.main_tab.set_status_text("yt-dlp not found")
            self.options_tab.append_log(
                "Warning: yt-dlp executable not detected. Configure its path in the Options tab."
            )

    # --- Settings sync ---

    def _persist_settings(self) -> None:
        self.advance_tab.save_to_config(self.config)
        self.options_tab.save_to_config(self.config)
        self.config.max_concurrent_downloads = self.downloads_tab.max_spin.value()
        self.config.save()

    def _on_options_changed(self) -> None:
        self._persist_settings()
        self.main_tab.set_default_output(
            self.config.resolved_output_dir(),
            self.config.default_container,
            self.config.filename_template,
        )

    def _on_max_concurrent_changed(self, value: int) -> None:
        self.download_manager.set_max_concurrent(value)
        self._persist_settings()

    def _on_monitor_from_main(self, enabled: bool) -> None:
        self.options_tab.set_clipboard_monitor_state(enabled)
        self._persist_settings()

    def _on_monitor_from_options(self, enabled: bool) -> None:
        self.main_tab.set_clipboard_monitor_state(enabled)
        self._persist_settings()

    def _on_container_changed_from_advance(self, container: str) -> None:
        self.options_tab.set_default_container(container)
        self.main_tab.update_container_extension(container)
        self._persist_settings()

    def _on_container_changed_from_options(self, container: str) -> None:
        self.advance_tab.set_container(container)
        self.main_tab.update_container_extension(container)
        self._persist_settings()

    def _set_always_on_top(self, enabled: bool) -> None:
        self._act_top.blockSignals(True)
        self._act_top.setChecked(enabled)
        self._act_top.blockSignals(False)
        self.options_tab.always_on_top_chk.blockSignals(True)
        self.options_tab.always_on_top_chk.setChecked(enabled)
        self.options_tab.always_on_top_chk.blockSignals(False)

        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        if was_visible:
            self.show()
        self._persist_settings()

    # --- Clipboard monitor ---

    def _on_clipboard_changed(self) -> None:
        if not self.config.monitor_clipboard:
            return
        text = (QApplication.clipboard().text() or "").strip()
        if not text or text == self._last_clipboard_text:
            return
        self._last_clipboard_text = text
        try:
            valid_url = validate_url(text)
        except ValueError:
            return
        self.main_tab.set_url(valid_url)
        self.tabs.setCurrentWidget(self.main_tab)
        if self.config.auto_analyze_clipboard and not self._analyze_worker:
            self._start_analyze(valid_url)

    # --- Analyze flow ---

    def _start_analyze(self, raw_url: str) -> None:
        self._persist_settings()
        try:
            url = validate_url(raw_url)
            validate_proxy_url(self.config.proxy)
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Input", str(exc))
            return

        ytdlp_exe = self.config.resolved_ytdlp()
        if not ytdlp_exe:
            QMessageBox.warning(
                self,
                "yt-dlp Not Found",
                "Could not locate yt-dlp. Please install yt-dlp or set its path in the Options tab.",
            )
            self.tabs.setCurrentWidget(self.options_tab)
            return

        self._analyze_seq += 1
        self.main_tab.set_analyzing(True)
        self.main_tab.clear_thumbnail()

        cmd = build_analyze_command(
            ytdlp_exe=ytdlp_exe,
            url=url,
            cookie_mode=self.config.cookie_mode,
            cookie_browser=self.config.cookie_browser,
            cookie_browser_profile=self.config.cookie_browser_profile,
            cookie_file=self.config.cookie_file,
            proxy=self.config.proxy,
            force_ipv4=self.config.force_ipv4,
            extra_args=self.config.extra_args,
        )
        self._analyze_worker = AnalyzeWorker(cmd, url, self)
        self._analyze_worker.log_line.connect(self.options_tab.append_log)
        self._analyze_worker.finished_analyze.connect(self._on_analyze_finished)
        self._analyze_worker.failed.connect(self._on_analyze_failed)
        self._analyze_worker.start()

    def _cancel_analyze(self) -> None:
        if self._analyze_worker:
            self._analyze_worker.cancel()

    def _on_analyze_finished(self, info: VideoInfo) -> None:
        self._analyze_worker = None
        self.main_tab.set_analyzing(False)
        self.main_tab.set_video_info(info, auto_select_sub=self.config.embed_subtitles)
        self.main_tab.set_status_text("Ready")

        if info.thumbnail_url:
            seq = self._analyze_seq
            self._thumb_worker = ThumbnailLoader(seq, info.thumbnail_url, self)
            self._thumb_worker.loaded.connect(self._on_thumbnail_loaded)
            self._thumb_worker.start()

    def _on_thumbnail_loaded(self, request_id: int, data: bytes) -> None:
        if request_id == self._analyze_seq:
            self.main_tab.set_thumbnail_bytes(data)

    def _on_analyze_failed(self, error_msg: str) -> None:
        self._analyze_worker = None
        self.main_tab.set_analyzing(False)
        if "cancelled" in error_msg.lower():
            self.main_tab.set_status_text("Cancelled")
        else:
            self.main_tab.set_status_text("Error")
            QMessageBox.critical(self, "Analyze Failed", error_msg)

    # --- Download & Queue flow ---

    def _validate_advance_fields(self) -> None:
        validate_proxy_url(self.config.proxy)
        validate_rate_limit(self.config.rate_limit)
        if self.advance_tab.clip_enabled_chk.isChecked():
            validate_clip_time(self.advance_tab.clip_start_edit.text())
            validate_clip_time(self.advance_tab.clip_end_edit.text())

    def _confirm_ffmpeg_if_needed(self, needs_ffmpeg: bool, ffmpeg_exe: str) -> bool:
        if not needs_ffmpeg or ffmpeg_exe:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("ffmpeg Not Found")
        box.setText(
            "ffmpeg was not detected. Merging video+audio or embedding subtitles/metadata "
            "requires ffmpeg.\n\nDo you want to continue anyway or configure ffmpeg in Options?"
        )
        cont_btn = box.addButton("Continue Anyway", QMessageBox.ButtonRole.AcceptRole)
        opt_btn = box.addButton("Open Options", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() == opt_btn:
            self.tabs.setCurrentWidget(self.options_tab)
            return False
        return box.clickedButton() == cont_btn

    def _build_request(
        self,
        url: str,
        out_path: str,
        mode: str = "combined",
        quality_preset: str = "best",
        auto_sub_fallback: bool = False,
        embed_subtitles_override: bool | None = None,
    ) -> DownloadRequest:
        vf = self.main_tab.selected_video_format() if mode in ("combined", "video") else None
        af = self.main_tab.selected_audio_format() if mode in ("combined", "audio") else None
        sf = self.main_tab.selected_subtitle_format() if mode in ("combined", "subtitle") else None
        aria2c_exe = self.config.resolved_aria2c()
        use_aria2c = self.config.use_aria2c and bool(aria2c_exe)
        embed_subs = (
            self.config.embed_subtitles
            if embed_subtitles_override is None
            else embed_subtitles_override
        )
        return DownloadRequest(
            url=url,
            output_path=out_path,
            mode=mode,
            video_format_id=vf.format_id if vf else None,
            audio_format_id=af.format_id if af else None,
            subtitle=sf,
            download_thumbnail=self.main_tab.dl_thumb_chk.isChecked(),
            cookie_mode=self.config.cookie_mode,
            cookie_browser=self.config.cookie_browser,
            cookie_browser_profile=self.config.cookie_browser_profile,
            cookie_file=self.config.cookie_file,
            proxy=self.config.proxy,
            force_ipv4=self.config.force_ipv4,
            rate_limit=self.config.rate_limit,
            use_aria2c=use_aria2c,
            aria2c_connections=self.config.aria2c_connections,
            concurrent_fragments=self.config.concurrent_fragments,
            container_format=self.config.default_container,
            embed_subtitles=embed_subs,
            keep_external_subtitles=self.config.keep_external_subtitles,
            auto_sub_fallback=auto_sub_fallback,
            quality_preset=quality_preset,
            filename_template=self.config.filename_template,
            embed_thumbnail=self.config.embed_thumbnail,
            embed_metadata=self.config.embed_metadata,
            embed_chapters=self.config.embed_chapters,
            split_chapters=self.config.split_chapters,
            force_overwrite=self.config.force_overwrite,
            sponsorblock_remove=self.config.sponsorblock_remove,
            clip_enabled=self.advance_tab.clip_enabled_chk.isChecked(),
            clip_start=self.advance_tab.clip_start_edit.text().strip(),
            clip_end=self.advance_tab.clip_end_edit.text().strip(),
            force_keyframes=self.advance_tab.force_keyframes_chk.isChecked(),
            extra_args=self.config.extra_args,
        )

    def _enqueue_from_main(self, mode: str, switch_focus: bool, track_main: bool) -> None:
        self._persist_settings()
        try:
            url = validate_url(self.main_tab.current_url())
            self._validate_advance_fields()
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Input", str(exc))
            return

        ytdlp_exe = self.config.resolved_ytdlp()
        if not ytdlp_exe:
            QMessageBox.warning(
                self,
                "yt-dlp Not Found",
                "Could not locate yt-dlp. Please set its path in the Options tab.",
            )
            self.tabs.setCurrentWidget(self.options_tab)
            return

        sf = self.main_tab.selected_subtitle_format()
        if mode == "subtitle" and sf is None:
            QMessageBox.information(self, "No Subtitle Selected", "Select a subtitle language first.")
            return

        out_path = self.main_tab.current_output_path()
        target_dir = Path(out_path) if (Path(out_path).is_dir() or not Path(out_path).suffix) else Path(out_path).parent
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, "Output Folder Error", f"Cannot create '{target_dir}':\n{exc}")
            return

        ffmpeg_exe = self.config.resolved_ffmpeg()
        aria2c_exe = self.config.resolved_aria2c()
        needs_ffmpeg = mode == "combined" and (
            self.main_tab.selected_video_format() is not None
            or self.config.embed_subtitles
            or self.config.embed_thumbnail
            or self.config.embed_metadata
        )
        if not self._confirm_ffmpeg_if_needed(needs_ffmpeg, ffmpeg_exe):
            return

        is_analyzed = self.main_tab.current_info() is not None
        req = self._build_request(
            url=url,
            out_path=out_path,
            mode=mode,
            auto_sub_fallback=(mode == "combined" and not is_analyzed),
        )
        title = self.main_tab.title_edit.text().strip() or url
        fmt_summary = self._describe_main_format(mode)
        job = self.download_manager.enqueue(
            req,
            title=title,
            format_summary=fmt_summary,
            ytdlp_exe=ytdlp_exe,
            ffmpeg_exe=ffmpeg_exe,
            aria2c_exe=aria2c_exe,
        )
        if track_main:
            self._tracked_job_id = job.job_id
            self.main_tab.update_from_job(job)
        else:
            self.main_tab.set_status_text("Added to Downloads")
        if switch_focus:
            self.tabs.setCurrentWidget(self.downloads_tab)

    def _describe_main_format(self, mode: str) -> str:
        if mode == "subtitle":
            sf = self.main_tab.selected_subtitle_format()
            return f"Sub ({sf.lang})" if sf else "Subtitle"
        if mode == "audio":
            af = self.main_tab.selected_audio_format()
            return f"Audio ({af.ext})" if af else "Audio"
        if mode == "video":
            vf = self.main_tab.selected_video_format()
            return f"Video ({vf.resolution})" if vf else "Video"
        vf = self.main_tab.selected_video_format()
        res = vf.resolution if vf else "Best"
        return f"{res} ({self.config.default_container})"

    def _open_batch_dialog(self) -> None:
        self._persist_settings()
        ytdlp_exe = self.config.resolved_ytdlp()
        if not ytdlp_exe:
            QMessageBox.warning(self, "yt-dlp Not Found", "Configure yt-dlp in Options first.")
            self.tabs.setCurrentWidget(self.options_tab)
            return

        dlg = BatchAddDialog(
            default_output_dir=self.config.resolved_output_dir(),
            default_container=self.config.default_container,
            default_embed_subs=self.config.embed_subtitles,
            parent=self,
        )
        if dlg.exec() != BatchAddDialog.DialogCode.Accepted:
            return

        out_dir = Path(dlg.output_dir() or self.config.resolved_output_dir())
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, "Output Folder Error", f"Cannot create '{out_dir}':\n{exc}")
            return

        ffmpeg_exe = self.config.resolved_ffmpeg()
        aria2c_exe = self.config.resolved_aria2c()
        preset = dlg.quality_preset()
        container = dlg.container()
        embed_subs = dlg.embed_subtitles()

        for url in dlg.selected_urls():
            req = DownloadRequest(
                url=url,
                output_path=str(out_dir),
                mode="combined",
                cookie_mode=self.config.cookie_mode,
                cookie_browser=self.config.cookie_browser,
                cookie_browser_profile=self.config.cookie_browser_profile,
                cookie_file=self.config.cookie_file,
                proxy=self.config.proxy,
                force_ipv4=self.config.force_ipv4,
                rate_limit=self.config.rate_limit,
                use_aria2c=self.config.use_aria2c and bool(aria2c_exe),
                aria2c_connections=self.config.aria2c_connections,
                concurrent_fragments=self.config.concurrent_fragments,
                container_format=container,
                embed_subtitles=embed_subs,
                keep_external_subtitles=self.config.keep_external_subtitles,
                auto_sub_fallback=embed_subs,
                quality_preset=preset,
                filename_template=self.config.filename_template,
                embed_thumbnail=self.config.embed_thumbnail,
                embed_metadata=self.config.embed_metadata,
                embed_chapters=self.config.embed_chapters,
                split_chapters=self.config.split_chapters,
                force_overwrite=self.config.force_overwrite,
                sponsorblock_remove=self.config.sponsorblock_remove,
                extra_args=self.config.extra_args,
            )
            fmt_label = f"{preset} ({container})" if preset != "audio" else "Audio Only"
            self.download_manager.enqueue(
                req,
                title=url,
                format_summary=fmt_label,
                ytdlp_exe=ytdlp_exe,
                ffmpeg_exe=ffmpeg_exe,
                aria2c_exe=aria2c_exe,
            )

    def _on_job_updated(self, job: DownloadJob) -> None:
        self.downloads_tab.update_job(job)
        if job.job_id == self._tracked_job_id:
            self.main_tab.update_from_job(job)

    def _update_downloads_tab_title(self, active: int, queued: int) -> None:
        if active == 0 and queued == 0:
            self.tabs.setTabText(self._downloads_tab_idx, "Downloads")
        elif queued > 0:
            self.tabs.setTabText(
                self._downloads_tab_idx, f"Downloads ({active} active, {queued} queued)"
            )
        else:
            self.tabs.setTabText(self._downloads_tab_idx, f"Downloads ({active} active)")

    def _retry_job(self, job_id: str) -> None:
        self.download_manager.retry_job(
            job_id,
            ytdlp_exe=self.config.resolved_ytdlp(),
            ffmpeg_exe=self.config.resolved_ffmpeg(),
            aria2c_exe=self.config.resolved_aria2c(),
        )

    def _retry_failed_jobs(self) -> None:
        for job in self.download_manager.jobs_list():
            if job.status in ("Error", "Cancelled"):
                self._retry_job(job.job_id)

    def _open_job_folder(self, job_id: str) -> None:
        job = self.download_manager.get_job(job_id)
        if not job:
            return
        path = Path(job.final_output_path or job.request.output_path)
        if path.is_file() and os.name == "nt":
            subprocess.Popen(["explorer", f"/select,{path!s}"])
            return
        folder = path if path.is_dir() else path.parent
        if folder.exists():
            if os.name == "nt":
                os.startfile(str(folder))
            else:
                subprocess.Popen(["xdg-open", str(folder)])

    # --- Update yt-dlp ---

    def _start_update_ytdlp(self) -> None:
        if self._update_worker and self._update_worker.isRunning():
            return
        ytdlp_exe = self.config.resolved_ytdlp()
        self.options_tab.set_updating_ytdlp(True, "Updating yt-dlp...")
        self._update_worker = UpdateWorker(ytdlp_exe, managed_bin_dir(), self)
        self._update_worker.log_line.connect(self.options_tab.append_log)
        self._update_worker.finished_update.connect(self._on_update_finished)
        self._update_worker.start()

    def _on_update_finished(self, _ok: bool, summary: str) -> None:
        self._update_worker = None
        self.options_tab.set_updating_ytdlp(False, summary)
        self.options_tab.refresh_detected_tools()

    # --- Quick menu & close ---

    def _open_default_folder(self) -> None:
        folder = Path(self.config.resolved_output_dir())
        if folder.exists() and os.name == "nt":
            os.startfile(str(folder))

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "About YT-DLP-GUI",
            f"<b>YT-DLP-GUI</b> v{__version__}<br>"
            "PySide6 desktop GUI wrapper for <code>yt-dlp</code>.<br><br>"
            "Supports concurrent multi-video downloads, format selection, thumbnail previews, "
            "automatic subtitle embedding, cookies, proxies, aria2c acceleration, and clipping.",
        )

    def closeEvent(self, event) -> None:
        if self.download_manager.has_active_jobs():
            reply = QMessageBox.question(
                self,
                "Downloads in Progress",
                "One or more downloads are still running or queued.\n"
                "Do you want to cancel them and exit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return

        self.config.window_width = self.width()
        self.config.window_height = self.height()
        self._persist_settings()

        if self._analyze_worker and self._analyze_worker.isRunning():
            self._analyze_worker.cancel()
            self._analyze_worker.wait(2000)
        self.download_manager.shutdown()
        super().closeEvent(event)
