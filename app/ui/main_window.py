"""Application shell and navigation. Work is owned by the source and queue controllers."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, QUrl
from PySide6.QtGui import QCloseEvent, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from app import __version__
from app.config import AppConfig, managed_bin_dir
from app.core.planner import Tools
from app.core.validation import validate_url
from app.icons import app_icon
from app.models import DownloadJob, DownloadRequest, JobState
from app.services.download_manager import DownloadManager
from app.services.output import Conflict
from app.services.workers import UpdateWorker
from app.ui.batch_dialog import BatchAddDialog
from app.ui.controls import PLAYER_HINT, label
from app.ui.copy_dialog import CopyDialog
from app.ui.downloads_tab import DownloadsTab
from app.ui.main_tab import MainTab
from app.ui.options_tab import OptionsTab


class MainWindow(QMainWindow):
    def __init__(self, config: AppConfig | None = None, *, probe: bool = True) -> None:
        super().__init__()
        self.config = config or AppConfig.load()
        self._closing = False
        self._update: UpdateWorker | None = None
        self._seen: dict[str, JobState] = {}
        self._save = QTimer(self)
        self._save.setSingleShot(True)
        self._save.setInterval(450)
        self._save.timeout.connect(self._persist)
        self.download_manager = DownloadManager(self.config.max_concurrent_downloads, self)
        self.download_manager.on_conflict = self._conflict
        self.setWindowTitle("yt-dlp GUI   ·   v" + __version__)
        self.setWindowIcon(app_icon())
        self.setMinimumSize(780, 500)
        screen = self.screen().availableGeometry()
        self.resize(
            min(screen.width(), self.config.window_width),
            min(screen.height() - 40, self.config.window_height),
        )
        self._build()
        self._connect()
        if self.config.always_on_top:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        if probe:
            self.options_tab.refresh_detected_tools()
        self.main_tab.url.setFocus()

    def _build(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        vertical = QVBoxLayout(root)
        vertical.setContentsMargins(0, 0, 0, 0)
        vertical.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("bar")
        top = QHBoxLayout(bar)
        top.setContentsMargins(17, 0, 12, 0)
        top.setSpacing(9)
        badge = label()
        badge.setPixmap(app_icon().pixmap(30, 30))
        top.addWidget(badge)
        top.addWidget(label("yt-dlp GUI", "brand"))
        top.addSpacing(7)
        self.tabs = QTabBar()
        self.tabs.setObjectName("nav")
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        for name in ("New download", "Downloads", "Settings"):
            self.tabs.addTab(name)
        top.addWidget(self.tabs)
        top.addStretch(1)
        vertical.addWidget(bar)
        self.pages = QStackedWidget()
        self.main_tab = MainTab(self.config)
        self.downloads_tab = DownloadsTab(self.download_manager)
        self.options_tab = OptionsTab(self.config)
        for page in (self.main_tab, self.downloads_tab, self.options_tab):
            self.pages.addWidget(page)
        vertical.addWidget(self.pages, 1)
        self.setCentralWidget(root)
        self.tabs.currentChanged.connect(self.pages.setCurrentIndex)
        for i in range(3):
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, lambda n=i: self.tabs.setCurrentIndex(n))
        QShortcut(QKeySequence("Ctrl+L"), self, self._go_new)
        QShortcut(QKeySequence("Ctrl+Return"), self, self._shortcut_submit)
        QShortcut(QKeySequence("Ctrl+Enter"), self, self._shortcut_submit)
        QShortcut(
            QKeySequence("Ctrl+Shift+V"), self, lambda: self._batch(QApplication.clipboard().text())
        )

    def _connect(self) -> None:
        main = self.main_tab
        main.download_requested.connect(self._download)
        main.batch_requested.connect(self._batch)
        main.downloads_requested.connect(lambda: self.tabs.setCurrentIndex(1))
        main.setup_requested.connect(lambda: self._settings("Firefox"))
        main.tools_requested.connect(lambda: self._settings("Tools"))
        main.settings_changed.connect(self._save.start)
        self.downloads_tab.action.connect(self._action)
        self.downloads_tab.new_download.connect(self._go_new)
        self.options_tab.settings_changed.connect(self._setting)
        self.options_tab.update_ytdlp_requested.connect(self._update_tool)
        self.options_tab.tools_checked.connect(self._preflight_result)
        self.download_manager.log_line.connect(self.options_tab.append_log)
        self.download_manager.job_updated.connect(self._job_updated)
        self.download_manager.job_removed.connect(lambda key: self._seen.pop(key, None))
        self.download_manager.active_count_changed.connect(self._counts)
        QApplication.clipboard().dataChanged.connect(self._clipboard_changed)

    def _settings(self, name: str) -> None:
        self.tabs.setCurrentIndex(2)
        self.options_tab.open_page(name)

    def _go_new(self) -> None:
        self.tabs.setCurrentIndex(0)
        self.main_tab.url.setFocus()
        self.main_tab.url.selectAll()

    def _shortcut_submit(self) -> None:
        if self.tabs.currentIndex() == 0 and self.main_tab.editor.submit.isEnabled():
            self._download()

    def _setting(self, key: str) -> None:
        if key == "always_on_top":
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.config.always_on_top)
            self.show()
        elif key == "max_concurrent_downloads":
            self.download_manager.set_max_concurrent(self.config.max_concurrent_downloads)
        elif key == "monitor_clipboard" and not self.config.monitor_clipboard:
            self.main_tab.offer_clipboard("")
        self.main_tab.editor.apply_default(key)
        self._save.start()

    def _persist(self) -> None:
        if not self.config.save():
            self.options_tab.status.setText(
                "Could not save settings. Check the configuration folder permissions."
            )
            self.main_tab.footer.setText("Settings could not be saved.")

    def _clipboard_changed(self) -> None:
        if not self.config.monitor_clipboard or self._closing:
            return
        main = self.main_tab
        try:
            link = validate_url(QApplication.clipboard().text())
        except ValueError:
            main.offer_clipboard("")
            return
        if (
            self.config.auto_analyze_clipboard
            and not main.url.text().strip()
            and not main.source.busy
            and not QApplication.activeModalWidget()
            and self.tabs.currentIndex() == 0
        ):
            main.url.setText(link)
            main.source.analyze()
        else:
            main.offer_clipboard(link)

    def _preflight_result(self, results: dict[str, tuple[str, str]]) -> None:
        missing = [name for name in ("ytdlp", "ffmpeg", "ffprobe") if not results[name][1]]
        if (
            not missing
            and not self.main_tab.source.page
            and not self.download_manager.has_active_jobs()
        ):
            self.main_tab.tools.hide()
            self.main_tab.footer.setText("Enter to analyze   ·   Ctrl+Enter to download")
        if missing and not self.main_tab.source.page:
            self.main_tab.footer.setText("Check " + ", ".join(missing) + " in Settings → Tools.")
            self.main_tab.tools.setVisible(True)
        self.options_tab.append_log(
            "Tool check complete." if not missing else "Check tools in Settings · " + ", ".join(missing)
        )

    def _download(self) -> None:
        main = self.main_tab
        if main.source.busy or self._closing:
            return
        try:
            req = main.editor.request(main.source.page)
            info = main.source.info
            title = (
                Path(req.output_path).name
                if req.title_hint and not req.is_folder and req.container_format != "auto"
                else (info.title if info else req.title_hint)
            )
            self.download_manager.submit(req, title, Tools.resolve(self.config))
        except ValueError as exc:
            main.editor.show_error(str(exc))
            main.tools.show()
            return
        self.options_tab.append_log("Added a download.")
        if req.captured:
            main.clear_source()
        else:
            main.editor.advanced.extra.setText(
                "" if self.config.review_imported_args else self.config.extra_args
            )
            main.editor.advanced.allow_format = False
            main.editor.refresh_preview()
        main.footer.setText("Added to Downloads. Paste another link to continue.")
        main.url.setFocus()
        main.url.selectAll()

    def _batch(self, initial: str = "") -> None:
        dialog = BatchAddDialog(self.config, initial, self)
        dialog.settings_changed.connect(lambda: self._setting("extra_args"))
        if dialog.exec():
            tools = Tools.resolve(self.config)
            for req in dialog.requests:
                self.download_manager.submit(req, "", tools)
            self.tabs.setCurrentIndex(1)
        dialog.deleteLater()

    def _counts(self, active: int, queued: int) -> None:
        total = active + queued
        self.tabs.setTabText(1, f"Downloads  ({total})" if total else "Downloads")
        if total:
            self.main_tab.footer.setText(f"{active} active   ·   {queued} queued")

    def _job_updated(self, job: DownloadJob) -> None:
        if self._seen.get(job.job_id) == job.status:
            return
        self._seen[job.job_id] = job.status
        if job.status.terminal:
            text = job.status.value
            if job.error_message:
                text += "  ·  " + job.error_message
            self.options_tab.append_log(f"{job.job_id}  ·  " + text)
            self.main_tab.footer.setText(text)

    def _action(self, key: str, action: str) -> None:
        manager = self.download_manager
        job = manager.get_job(key)
        if action == "copy":
            self._copy_dialog(job)
        elif action == "retry_failed":
            manager.retry_failed(Tools.resolve(self.config))
        elif action == "cancel_all":
            if (
                QMessageBox.question(self, "Cancel downloads", "Cancel every running and queued job?")
                == QMessageBox.StandardButton.Yes
            ):
                manager.cancel_all()
        elif not job:
            return
        elif action == "remove":
            manager.remove_job(key)
        elif action == "cancel":
            manager.cancel_job(key)
        elif action == "capture":
            self._go_new()
            self.main_tab.url.setText(job.request.source_page)
            self.main_tab.source.sniff()
        elif action in ("retry", "folder_retry"):
            folder = ""
            if action == "folder_retry":
                folder = QFileDialog.getExistingDirectory(
                    self, "Choose a new destination", self.config.resolved_output_dir()
                )
                if not folder:
                    return
            manager.retry(key, Tools.resolve(self.config), folder)
        elif action in ("folder", "recover"):
            path = Path(job.final_output_path or job.request.output_path)
            folder_path = (
                Path(job.recovery_dir)
                if action == "recover"
                else path
                if not job.final_output_path and job.request.is_folder
                else path.parent
            )
            if not folder_path.is_dir() or not QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(folder_path.absolute()))
            ):
                QMessageBox.warning(
                    self,
                    "Folder unavailable",
                    "The folder is unavailable. Check the path or reconnect the drive.",
                )
        elif action == "details":
            self._details(job)

    def _details(self, job: DownloadJob) -> None:
        dlg = QMessageBox(self)
        dlg.setWindowTitle("Download details")
        dlg.setTextFormat(Qt.TextFormat.PlainText)
        dlg.setText(job.title)
        details = [job.format_summary, job.status.value, job.error_message, *job.artifacts]
        if job.status == JobState.DONE and job.request.captions == "windows":
            details.append(PLAYER_HINT)
        if job.recovery_dir:
            details.append("Recovery files in " + job.recovery_dir)
        dlg.setInformativeText("\n\n".join(t for t in details if t))
        dlg.setStandardButtons(QMessageBox.StandardButton.Close)
        options: dict[QAbstractButton, str] = {}
        for available, text, action in (
            (bool(job.final_output_path), "Open folder", "folder"),
            (
                bool(job.final_output_path and job.request.target_mode in ("combined", "video")),
                "Save Windows copy…",
                "copy",
            ),
            (bool(job.recovery_dir), "Recovery files", "recover"),
            (
                job.status == JobState.FAILED and not job.request.captured,
                "Choose folder and retry…",
                "folder_retry",
            ),
        ):
            if available:
                options[dlg.addButton(text, QMessageBox.ButtonRole.ActionRole)] = action
        dlg.exec()
        choice = options.get(dlg.clickedButton())
        dlg.deleteLater()
        if choice:
            self._action(job.job_id, choice)

    def _copy_dialog(self, job: DownloadJob | None) -> None:
        tools = Tools.resolve(self.config)
        if not tools.ffprobe or not tools.ffmpeg:
            QMessageBox.information(
                self, "Save Windows copy", "Choose FFmpeg and FFprobe in Settings → Tools first."
            )
            self._settings("Tools")
            return
        sidecar = None
        if job and job.final_output_path:
            path = job.final_output_path
            sidecar = next(
                (Path(p) for p in job.artifacts if Path(p).suffix.lower() in (".srt", ".vtt", ".ass")),
                None,
            )
        else:
            path = QFileDialog.getOpenFileName(
                self,
                "Select an existing video",
                self.config.resolved_output_dir(),
                "Videos (*.mp4 *.mkv *.mov *.webm *.m4v *.avi *.ts);;All files (*)",
            )[0]
        if path:
            dialog = CopyDialog(Path(path), tools, self, sidecar)
            dialog.submitted.connect(self._copy_submit)
            dialog.open()

    def _copy_submit(self, req: DownloadRequest) -> None:
        self.download_manager.submit(req, Path(req.output_path).name, Tools.resolve(self.config))
        self.tabs.setCurrentIndex(1)

    def _conflict(self, conflict: Conflict) -> None:
        if self._closing:
            conflict.answer = "cancel"
            conflict.resolved.set()
            return
        msg = QMessageBox(self)
        msg.setWindowTitle("Files already exist")
        msg.setTextFormat(Qt.TextFormat.PlainText)
        paths = [str(path) for path in conflict.paths]
        count = len(paths)
        msg.setText("This file already exists." if count == 1 else f"{count} files already exist.")
        preview = paths[:6]
        if count > len(preview):
            preview.append(f"… and {count - len(preview)} more. Show Details to see the full list.")
            msg.setDetailedText("\n".join(paths))
        msg.setInformativeText("\n".join(preview))
        keep = msg.addButton("Keep both", QMessageBox.ButtonRole.AcceptRole)
        skip = msg.addButton("Skip", QMessageBox.ButtonRole.RejectRole)
        overwrite = msg.addButton(
            "Replace" if count == 1 else f"Replace all {count}", QMessageBox.ButtonRole.DestructiveRole
        )
        msg.setDefaultButton(keep)
        msg.exec()
        answers: dict[QAbstractButton, str] = {keep: "keep", skip: "skip", overwrite: "replace"}
        conflict.answer = answers.get(msg.clickedButton(), "cancel")
        conflict.resolved.set()
        msg.deleteLater()

    def _update_tool(self) -> None:
        if self._update:
            return
        if self.download_manager.has_active_jobs() or self.main_tab.source.busy:
            self.options_tab.update_status.setText("Finish or stop running jobs before updating.")
            return
        if self.config.ytdlp_path:
            answer = QMessageBox.question(
                self,
                "Install yt-dlp",
                "Install and switch to the managed version? Your existing path and binary will stay on disk.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.options_tab.update_btn.setEnabled(False)
        self.options_tab.update_status.setText("Downloading and verifying the official release…")
        self._update = task = UpdateWorker(managed_bin_dir(), self)
        task.finished.connect(self._updated)
        task.finished.connect(task.deleteLater)
        task.start()

    def _updated(self) -> None:
        task = self._update
        self._update = None
        if not task or self._closing:
            return
        if task.path:
            self.options_tab.use_managed_path(task.path)
            self.options_tab.refresh_detected_tools()
        message = task.error or "Installed and verified yt-dlp " + task.version
        self.options_tab.update_status.setText(message)
        self.options_tab.append_log(message)
        self.options_tab.update_btn.setEnabled(True)

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._closing:
            if self.download_manager.has_active_jobs():
                result = QMessageBox.question(
                    self,
                    "Downloads in progress",
                    "Cancel running and queued jobs and exit?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if result != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
            self._closing = True
            self._save.stop()
            self.options_tab.shutdown()
            self.main_tab.source.change("")
            if self._update:
                self._update.cancel()
            self.download_manager.shutdown()
            if not self.isMaximized():
                self.config.window_width = self.width()
                self.config.window_height = self.height()
            self._persist()
        if any(w.isRunning() for w in self.findChildren(QThread)):
            event.ignore()
            self.setEnabled(False)
            self.setWindowTitle("Finishing background tasks…")
            QTimer.singleShot(75, self, self.close)
            return
        event.accept()
