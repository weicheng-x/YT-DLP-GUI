"""Main tab providing URL analysis, stream selection, preview, and single/queued download."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.core.validation import sanitize_filename
from app.icons import (
    DOWNLOAD_SVG,
    FOLDER_OPEN_SVG,
    MONITOR_SVG,
    QUEUE_SVG,
    RADAR_SVG,
    SEARCH_SVG,
    STOP_SVG,
    svg_icon,
)
from app.models import (
    AudioFormat,
    CapturedStream,
    DownloadJob,
    FirefoxEnvStatus,
    ProgressInfo,
    SubtitleFormat,
    VideoFormat,
    VideoInfo,
    format_bytes,
    format_duration,
)
from app.widgets.code_viewer import LineNumberTextEdit
from app.widgets.thumbnail import ThumbnailWidget
from app.widgets.url_edit import UrlLineEdit


class MainTab(QWidget):
    """Primary single-URL analyzer and downloader view matching yt-dlp-gui layout."""

    analyze_requested = Signal(str)
    cancel_analyze_requested = Signal()
    sniff_requested = Signal(str)
    cancel_sniff_requested = Signal()
    captured_headers_cleared = Signal()
    mimic_firefox_toggled = Signal(bool)
    download_requested = Signal(str)  # "combined", "video", "audio", "subtitle"
    queue_requested = Signal(str)  # "combined"
    clipboard_monitor_toggled = Signal(bool)

    def __init__(
        self,
        default_output_dir: str,
        default_container: str = "mkv",
        filename_template: str = "%(title)s",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._default_output_dir = default_output_dir
        self._default_container = default_container
        self._filename_template = filename_template or "%(title)s"
        self._current_info: VideoInfo | None = None
        self._analyzed_url: str = ""
        self._captured_url: str = ""
        self._captured_stream: CapturedStream | None = None
        self._firefox_status: FirefoxEnvStatus | None = None
        self._is_analyzing = False
        self._is_sniffing = False
        self._user_edited_path = False
        self._last_status_style: tuple[bool, bool, bool] | None = None

        self._build_ui()
        self._connect_signals()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)
        root.addLayout(self._build_url_bar())
        root.addWidget(self._build_capture_banner())

        mid_layout = QHBoxLayout()
        mid_layout.setSpacing(10)
        mid_layout.addLayout(self._build_left_column(), 62)

        right_container = QWidget()
        right_container.setLayout(self._build_right_column())
        right_container.setMinimumWidth(275)
        right_container.setMaximumWidth(330)
        mid_layout.addWidget(right_container, 38)
        root.addLayout(mid_layout, 1)

        root.addLayout(self._build_bottom_bar())

    def _build_url_bar(self) -> QHBoxLayout:
        url_row = QHBoxLayout()
        url_row.setSpacing(6)

        self.url_edit = UrlLineEdit()
        self.url_edit.setPlaceholderText("Paste or drop video URL (e.g. https://www.youtube.com/watch?v=...)")

        self.monitor_btn = QPushButton()
        self.monitor_btn.setCheckable(True)
        self.monitor_btn.setProperty("iconOnly", True)
        self.monitor_btn.setFixedSize(34, 32)
        self.monitor_btn.setIcon(svg_icon(MONITOR_SVG, "#E6E6E6", 16))
        self.monitor_btn.setIconSize(QSize(16, 16))
        self.monitor_btn.setToolTip("Toggle Clipboard URL Monitor (auto-paste copied URLs)")

        self.analyze_btn = QPushButton(" Analyze")
        self.analyze_btn.setFixedHeight(32)
        self.analyze_btn.setMinimumWidth(94)
        self.analyze_btn.setIcon(svg_icon(SEARCH_SVG, "#E6E6E6", 15))
        self.analyze_btn.setIconSize(QSize(15, 15))

        self.sniff_btn = QPushButton(" Sniff Stream")
        self.sniff_btn.setProperty("secondary", True)
        self.sniff_btn.setFixedHeight(32)
        self.sniff_btn.setIcon(svg_icon(RADAR_SVG, "#E6E6E6", 15))
        self.sniff_btn.setIconSize(QSize(15, 15))
        self.sniff_btn.setToolTip(
            "Open URL in a native Firefox Private Window and listen for .m3u8 / .mpd / .mp4 streams via the companion extension"
        )

        url_row.addWidget(self.url_edit, 1)
        url_row.addWidget(self.monitor_btn)
        url_row.addWidget(self.analyze_btn)
        url_row.addWidget(self.sniff_btn)
        return url_row

    def _build_capture_banner(self) -> QWidget:
        banner = QWidget()
        banner.setVisible(False)
        row = QHBoxLayout(banner)
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(8)

        self.capture_info_lbl = QLabel("")
        self.capture_info_lbl.setProperty("statusOk", True)
        self.clear_capture_btn = QPushButton("Clear")
        self.clear_capture_btn.setProperty("compact", True)
        self.clear_capture_btn.setProperty("secondary", True)
        self.clear_capture_btn.setToolTip("Clear captured stream session headers")

        row.addWidget(self.capture_info_lbl, 1)
        row.addWidget(self.clear_capture_btn)
        self._capture_banner = banner
        return banner

    def _build_left_column(self) -> QVBoxLayout:
        left_col = QVBoxLayout()
        left_col.setSpacing(8)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Video title (auto-filled after Analyze)")
        self.title_edit.setFixedHeight(30)
        left_col.addWidget(self.title_edit)

        self.desc_edit = LineNumberTextEdit()
        self.desc_edit.setPlaceholderText("Video description...")
        self.desc_edit.setMinimumHeight(175)
        left_col.addWidget(self.desc_edit, 1)

        left_col.addLayout(self._build_format_grid())
        return left_col

    def _build_format_grid(self) -> QGridLayout:
        fmt_grid = QGridLayout()
        fmt_grid.setContentsMargins(0, 4, 0, 0)
        fmt_grid.setHorizontalSpacing(6)
        fmt_grid.setVerticalSpacing(6)

        mono_font = QFont("Consolas", 9)
        mono_font.setStyleHint(QFont.StyleHint.Monospace)

        self.video_combo = QComboBox()
        self.video_combo.setFont(mono_font)
        self.video_combo.setFixedHeight(30)
        self.video_dl_btn = self._make_small_dl_btn("Download Video stream only")

        self.audio_combo = QComboBox()
        self.audio_combo.setFont(mono_font)
        self.audio_combo.setFixedHeight(30)
        self.audio_dl_btn = self._make_small_dl_btn("Download Audio stream only")

        self.sub_combo = QComboBox()
        self.sub_combo.setFont(mono_font)
        self.sub_combo.setFixedHeight(30)
        self.sub_dl_btn = self._make_small_dl_btn("Download Subtitle only")

        rows = (
            ("Video", self.video_combo, self.video_dl_btn),
            ("Audio", self.audio_combo, self.audio_dl_btn),
            ("Subtitle", self.sub_combo, self.sub_dl_btn),
        )
        for row_idx, (label_text, combo, btn) in enumerate(rows):
            lbl = QLabel(label_text)
            lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            lbl.setFixedWidth(54)
            fmt_grid.addWidget(lbl, row_idx, 0)
            fmt_grid.addWidget(combo, row_idx, 1)
            fmt_grid.addWidget(btn, row_idx, 2)
        fmt_grid.setColumnStretch(1, 1)
        return fmt_grid

    def _build_right_column(self) -> QVBoxLayout:
        right_col = QVBoxLayout()
        right_col.setSpacing(8)

        self.thumbnail_widget = ThumbnailWidget()
        right_col.addWidget(self.thumbnail_widget)

        self.dl_thumb_chk = QCheckBox("Download Thumbnail")
        right_col.addWidget(self.dl_thumb_chk)

        self.mimic_firefox_chk = QCheckBox("Mimic Firefox Session")
        self.mimic_firefox_chk.setToolTip(
            "Use --cookies-from-browser firefox, --impersonate firefox (curl_cffi), and domain --referer"
        )
        right_col.addWidget(self.mimic_firefox_chk)

        self.firefox_warn_lbl = QLabel("")
        self.firefox_warn_lbl.setWordWrap(True)
        self.firefox_warn_lbl.setProperty("statusWarn", True)
        self.firefox_warn_lbl.setVisible(False)
        right_col.addWidget(self.firefox_warn_lbl)

        right_col.addStretch(1)

        stats_grid = QGridLayout()
        stats_grid.setContentsMargins(2, 4, 2, 2)
        stats_grid.setHorizontalSpacing(10)
        stats_grid.setVerticalSpacing(4)

        self.stat_downloader = self._add_stat_row(stats_grid, 0, "Downloader", "Native")
        self.stat_downloaded = self._add_stat_row(stats_grid, 1, "Downloaded", "0.00 MB")
        self.stat_total = self._add_stat_row(stats_grid, 2, "Total", "0.00 MB")
        self.stat_speed = self._add_stat_row(stats_grid, 3, "Speed", "0.00 KB/s")
        self.stat_elapsed = self._add_stat_row(stats_grid, 4, "Elapsed", "00:00")
        self.stat_status = self._add_stat_row(stats_grid, 5, "Status", "Idle")
        right_col.addLayout(stats_grid)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        right_col.addWidget(self.progress_bar)
        return right_col

    def _build_bottom_bar(self) -> QHBoxLayout:
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(6)

        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("Output file path...")
        self.output_edit.setFixedHeight(32)
        self.output_edit.setText(self._default_output_dir)

        self.open_folder_btn = QPushButton()
        self.open_folder_btn.setProperty("iconOnly", True)
        self.open_folder_btn.setFixedSize(34, 32)
        self.open_folder_btn.setIcon(svg_icon(FOLDER_OPEN_SVG, "#E6E6E6", 16))
        self.open_folder_btn.setIconSize(QSize(16, 16))
        self.open_folder_btn.setToolTip("Open output folder in Explorer")

        self.browse_btn = QPushButton("Browse")
        self.browse_btn.setFixedHeight(32)
        self.browse_btn.setMinimumWidth(78)

        self.queue_btn = QPushButton(" + Queue")
        self.queue_btn.setProperty("secondary", True)
        self.queue_btn.setFixedHeight(32)
        self.queue_btn.setIcon(svg_icon(QUEUE_SVG, "#E6E6E6", 14))
        self.queue_btn.setIconSize(QSize(14, 14))
        self.queue_btn.setToolTip("Add to Downloads queue without switching focus")

        self.download_btn = QPushButton(" Download")
        self.download_btn.setFixedHeight(32)
        self.download_btn.setMinimumWidth(108)
        self.download_btn.setIcon(svg_icon(DOWNLOAD_SVG, "#E6E6E6", 15))
        self.download_btn.setIconSize(QSize(15, 15))

        bottom_row.addWidget(self.output_edit, 1)
        bottom_row.addWidget(self.open_folder_btn)
        bottom_row.addWidget(self.browse_btn)
        bottom_row.addWidget(self.queue_btn)
        bottom_row.addWidget(self.download_btn)
        return bottom_row

    def _make_small_dl_btn(self, tooltip: str) -> QPushButton:
        btn = QPushButton()
        btn.setProperty("iconOnly", True)
        btn.setFixedSize(32, 30)
        btn.setIcon(svg_icon(DOWNLOAD_SVG, "#E6E6E6", 15))
        btn.setIconSize(QSize(15, 15))
        btn.setToolTip(tooltip)
        return btn

    def _add_stat_row(self, grid: QGridLayout, row: int, label_text: str, initial: str) -> QLabel:
        key_lbl = QLabel(label_text)
        key_lbl.setProperty("muted", True)
        val_lbl = QLabel(initial)
        val_lbl.setProperty("statValue", True)
        val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(key_lbl, row, 0)
        grid.addWidget(val_lbl, row, 1)
        return val_lbl

    def _connect_signals(self) -> None:
        self.url_edit.returnPressed.connect(self._on_analyze_clicked)
        self.url_edit.urlChanged.connect(self._on_url_changed)
        self.analyze_btn.clicked.connect(self._on_analyze_clicked)
        self.sniff_btn.clicked.connect(self._on_sniff_clicked)
        self.clear_capture_btn.clicked.connect(self._on_clear_capture_clicked)
        self.mimic_firefox_chk.toggled.connect(self._on_mimic_firefox_toggled)
        self.monitor_btn.toggled.connect(self._on_monitor_toggled)

        self.title_edit.textEdited.connect(self._on_title_edited)
        self.output_edit.textEdited.connect(self._on_output_manually_edited)

        self.video_dl_btn.clicked.connect(lambda: self._emit_download("video"))
        self.audio_dl_btn.clicked.connect(lambda: self._emit_download("audio"))
        self.sub_dl_btn.clicked.connect(lambda: self._emit_download("subtitle"))
        self.queue_btn.clicked.connect(self._on_queue_clicked)
        self.download_btn.clicked.connect(lambda: self._emit_download("combined"))

        self.browse_btn.clicked.connect(self._on_browse_clicked)
        self.open_folder_btn.clicked.connect(self._on_open_folder_clicked)

    # --- Public API ---

    def set_default_output(
        self, folder: str, container: str, filename_template: str = "%(title)s"
    ) -> None:
        self._default_output_dir = folder
        self._default_container = container
        self._filename_template = filename_template or "%(title)s"
        if not self._user_edited_path:
            title = self.title_edit.text().strip()
            if title:
                self._sync_output_path_from_title(title)
            else:
                self.output_edit.setText(folder)

    def update_container_extension(self, container: str) -> None:
        self._default_container = container
        current = self.output_edit.text().strip()
        if not current:
            return
        path = Path(current)
        if path.suffix and container != "auto":
            self.output_edit.setText(str(path.with_suffix(f".{container}")))

    def set_clipboard_monitor_state(self, enabled: bool) -> None:
        self.monitor_btn.blockSignals(True)
        self.monitor_btn.setChecked(enabled)
        self.monitor_btn.setProperty("toggleActive", enabled)
        self.monitor_btn.style().unpolish(self.monitor_btn)
        self.monitor_btn.style().polish(self.monitor_btn)
        self.monitor_btn.blockSignals(False)

    def set_url(self, url: str) -> None:
        self.url_edit.setText(url)

    def current_url(self) -> str:
        return self.url_edit.text().strip()

    def current_info(self) -> VideoInfo | None:
        return self._current_info

    def current_output_path(self) -> str:
        raw = self.output_edit.text().strip()
        title = self.title_edit.text().strip()
        ext = self._default_container if self._default_container != "auto" else "mkv"
        if not raw:
            if not title:
                return self._default_output_dir
            return str(Path(self._default_output_dir) / f"{sanitize_filename(title)}.{ext}")
        path = Path(raw)
        if path.is_dir():
            if not title:
                return str(path)
            return str(path / f"{sanitize_filename(title)}.{ext}")
        return raw

    def selected_video_format(self) -> VideoFormat | None:
        data = self.video_combo.currentData()
        return data if isinstance(data, VideoFormat) else None

    def selected_audio_format(self) -> AudioFormat | None:
        data = self.audio_combo.currentData()
        return data if isinstance(data, AudioFormat) else None

    def selected_subtitle_format(self) -> SubtitleFormat | None:
        data = self.sub_combo.currentData()
        return data if isinstance(data, SubtitleFormat) else None

    def set_video_info(self, info: VideoInfo, auto_select_sub: bool = True) -> None:
        self._current_info = info
        self._analyzed_url = info.url.strip()
        self._user_edited_path = False

        self.title_edit.setText(info.title)
        self.desc_edit.setPlainText(info.description)
        self.thumbnail_widget.set_duration(format_duration(info.duration))

        self.video_combo.clear()
        for vf in info.video_formats:
            self.video_combo.addItem(vf.display_label(), vf)
        self.video_combo.addItem("(None / Audio only)", None)

        self.audio_combo.clear()
        if info.audio_formats:
            for af in info.audio_formats:
                self.audio_combo.addItem(af.display_label(), af)
            self.audio_combo.addItem("(None)", None)
        else:
            self.audio_combo.addItem("(Included in Video / None)", None)

        self.sub_combo.clear()
        self.sub_combo.addItem("", None)
        first_manual_idx = -1
        for sf in info.subtitles:
            self.sub_combo.addItem(sf.display_label(), sf)
            if first_manual_idx == -1 and not sf.is_auto:
                first_manual_idx = self.sub_combo.count() - 1
        if auto_select_sub and first_manual_idx != -1:
            self.sub_combo.setCurrentIndex(first_manual_idx)

        self._sync_output_path_from_title(info.title)

    def set_thumbnail_bytes(self, data: bytes) -> None:
        self.thumbnail_widget.set_thumbnail_bytes(data)

    def clear_thumbnail(self) -> None:
        self.thumbnail_widget.clear()

    def set_analyzing(self, busy: bool) -> None:
        self._is_analyzing = busy
        if busy:
            self.analyze_btn.setText(" Cancel")
            self.analyze_btn.setIcon(svg_icon(STOP_SVG, "#FFFFFF", 14))
            self.analyze_btn.setProperty("danger", True)
            self.set_status_text("Analyzing...")
            self.progress_bar.setRange(0, 0)
        else:
            self.analyze_btn.setText(" Analyze")
            self.analyze_btn.setIcon(svg_icon(SEARCH_SVG, "#E6E6E6", 15))
            self.analyze_btn.setProperty("danger", False)
            self.progress_bar.setRange(0, 100)
        self.analyze_btn.style().unpolish(self.analyze_btn)
        self.analyze_btn.style().polish(self.analyze_btn)
        self._refresh_action_states()

    def set_sniffing(self, busy: bool) -> None:
        self._is_sniffing = busy
        if busy:
            self.sniff_btn.setText(" Cancel Sniff")
            self.sniff_btn.setIcon(svg_icon(STOP_SVG, "#FFFFFF", 14))
            self.sniff_btn.setProperty("danger", True)
            self.progress_bar.setRange(0, 0)
        else:
            self.sniff_btn.setText(" Sniff Stream")
            self.sniff_btn.setIcon(svg_icon(RADAR_SVG, "#E6E6E6", 15))
            self.sniff_btn.setProperty("danger", False)
            self.progress_bar.setRange(0, 100)
        self.sniff_btn.style().unpolish(self.sniff_btn)
        self.sniff_btn.style().polish(self.sniff_btn)
        self._refresh_action_states()

    def apply_captured_stream(self, stream: CapturedStream) -> None:
        self._captured_url = stream.stream_url.strip()
        self.set_captured_stream(stream)
        self.url_edit.blockSignals(True)
        self.url_edit.setText(stream.stream_url)
        self.url_edit.blockSignals(False)
        if stream.page_title and not self.title_edit.text().strip():
            self.title_edit.setText(stream.page_title)
            if not self._user_edited_path:
                self._sync_output_path_from_title(stream.page_title)

    def set_captured_stream(self, stream: CapturedStream | None) -> None:
        self._captured_stream = stream
        if stream is None:
            self._captured_url = ""
            self._capture_banner.setVisible(False)
            self.capture_info_lbl.setText("")
            return
        parts = ["Captured Stream"]
        if stream.referer:
            parts.append(f"Referer: {stream.referer[:48]}")
        headers_on = [
            label
            for label, val in (("UA", stream.user_agent), ("Cookie", stream.cookie))
            if val
        ]
        if headers_on:
            parts.append(" + ".join(headers_on) + " attached")
        self.capture_info_lbl.setText(" · ".join(parts))
        self._capture_banner.setVisible(True)

    def set_mimic_firefox_state(self, enabled: bool) -> None:
        self.mimic_firefox_chk.blockSignals(True)
        self.mimic_firefox_chk.setChecked(enabled)
        self.mimic_firefox_chk.blockSignals(False)
        self._refresh_firefox_warning()

    def set_firefox_env_status(self, status: FirefoxEnvStatus) -> None:
        self._firefox_status = status
        self._refresh_firefox_warning()

    def _refresh_firefox_warning(self) -> None:
        show = bool(
            self.mimic_firefox_chk.isChecked()
            and self._firefox_status is not None
            and self._firefox_status.has_warning
        )
        if show and self._firefox_status is not None:
            self.firefox_warn_lbl.setText(self._firefox_status.detail)
        self.firefox_warn_lbl.setVisible(show)

    def update_from_job(self, job: DownloadJob) -> None:
        self.update_progress(job.progress)
        self.set_elapsed(job.elapsed_secs)

    def update_progress(self, info: ProgressInfo) -> None:
        self.stat_downloader.setText(info.downloader)
        self.stat_downloaded.setText(format_bytes(info.downloaded_bytes))
        self.stat_total.setText(format_bytes(info.total_bytes))
        speed_txt = f"{format_bytes(info.speed_bytes)}/s" if info.speed_bytes > 0 else "0.00 KB/s"
        self.stat_speed.setText(speed_txt)
        self.set_status_text(info.status)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(round(info.percent))

    def set_elapsed(self, seconds: int) -> None:
        self.stat_elapsed.setText(format_duration(seconds))

    def set_status_text(self, text: str) -> None:
        self.stat_status.setText(text)
        lower = text.lower()
        style_flags = (
            lower in ("done", "ready") or "added to downloads" in lower,
            "error" in lower or "failed" in lower,
            "cancel" in lower,
        )
        if style_flags != self._last_status_style:
            self._last_status_style = style_flags
            self.stat_status.setProperty("statusOk", style_flags[0])
            self.stat_status.setProperty("statusErr", style_flags[1])
            self.stat_status.setProperty("statusWarn", style_flags[2])
            self.stat_status.style().unpolish(self.stat_status)
            self.stat_status.style().polish(self.stat_status)

    def reset_stats(self, downloader: str = "Native") -> None:
        self.stat_downloader.setText(downloader)
        self.stat_downloaded.setText("0.00 MB")
        self.stat_total.setText("0.00 MB")
        self.stat_speed.setText("0.00 KB/s")
        self.stat_elapsed.setText("00:00")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)

    # --- Internal slots ---

    def _refresh_action_states(self) -> None:
        ready = not self._is_analyzing and not self._is_sniffing
        self.analyze_btn.setEnabled(not self._is_sniffing)
        self.sniff_btn.setEnabled(not self._is_analyzing)
        self.download_btn.setEnabled(ready)
        self.queue_btn.setEnabled(ready)
        self.video_dl_btn.setEnabled(ready)
        self.audio_dl_btn.setEnabled(ready)
        self.sub_dl_btn.setEnabled(ready)

    def _on_url_changed(self, new_url: str) -> None:
        if self._current_info is not None and new_url != self._analyzed_url:
            self._clear_stale_metadata()
        if self._captured_stream is not None and new_url != self._captured_url:
            self.set_captured_stream(None)
            self.captured_headers_cleared.emit()

    def _on_sniff_clicked(self) -> None:
        if self._is_sniffing:
            self.cancel_sniff_requested.emit()
            return
        url = self.current_url()
        if url:
            self.sniff_requested.emit(url)

    def _on_clear_capture_clicked(self) -> None:
        self.set_captured_stream(None)
        self.captured_headers_cleared.emit()

    def _on_mimic_firefox_toggled(self, checked: bool) -> None:
        self._refresh_firefox_warning()
        self.mimic_firefox_toggled.emit(checked)

    def _clear_stale_metadata(self) -> None:
        self._current_info = None
        self._analyzed_url = ""
        self._user_edited_path = False
        self.title_edit.clear()
        self.desc_edit.clear()
        self.video_combo.clear()
        self.audio_combo.clear()
        self.sub_combo.clear()
        self.thumbnail_widget.clear()
        self.output_edit.setText(self._default_output_dir)

    def _on_monitor_toggled(self, checked: bool) -> None:
        self.monitor_btn.setProperty("toggleActive", checked)
        self.monitor_btn.style().unpolish(self.monitor_btn)
        self.monitor_btn.style().polish(self.monitor_btn)
        self.clipboard_monitor_toggled.emit(checked)

    def _on_analyze_clicked(self) -> None:
        if self._is_analyzing:
            self.cancel_analyze_requested.emit()
            return
        url = self.current_url()
        if url:
            self.analyze_requested.emit(url)

    def _on_queue_clicked(self) -> None:
        if not self._is_analyzing:
            self.queue_requested.emit("combined")

    def _emit_download(self, mode: str) -> None:
        if not self._is_analyzing:
            self.download_requested.emit(mode)

    def _on_title_edited(self, text: str) -> None:
        if not self._user_edited_path:
            self._sync_output_path_from_title(text)

    def _on_output_manually_edited(self, _text: str) -> None:
        self._user_edited_path = True

    def _sync_output_path_from_title(self, title: str) -> None:
        tpl = self._filename_template or "%(title)s"
        raw_info = self._current_info.raw_json if self._current_info else {}
        mapping = {
            "%(title)s": title or "video",
            "%(uploader)s": (self._current_info.uploader if self._current_info else "")
            or str(raw_info.get("uploader") or ""),
            "%(channel)s": str(raw_info.get("channel") or ""),
            "%(extractor)s": self._current_info.extractor if self._current_info else "",
            "%(id)s": str(raw_info.get("id") or ""),
            "%(upload_date)s": str(raw_info.get("upload_date") or ""),
        }
        rendered = tpl
        for token, val in mapping.items():
            rendered = rendered.replace(token, val)
        safe = sanitize_filename(rendered, fallback=sanitize_filename(title))
        ext = self._default_container if self._default_container != "auto" else "mkv"
        raw_cur = self.output_edit.text().strip()
        cur = Path(raw_cur) if raw_cur else Path(self._default_output_dir)
        directory = (
            cur
            if cur.is_dir()
            else (cur.parent if str(cur.parent) not in ("", ".") else Path(self._default_output_dir))
        )
        self.output_edit.setText(str(directory / f"{safe}.{ext}"))

    def _on_browse_clicked(self) -> None:
        current = self.current_output_path()
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Video As",
            current,
            "Matroska Video (*.mkv);;MP4 Video (*.mp4);;WebM Video (*.webm);;All Files (*.*)",
        )
        if file_path:
            self._user_edited_path = True
            self.output_edit.setText(file_path)

    def _on_open_folder_clicked(self) -> None:
        raw = self.output_edit.text().strip() or self._default_output_dir
        path = Path(raw)
        if path.is_file() and os.name == "nt":
            subprocess.Popen(["explorer", f"/select,{path!s}"])
            return
        target = path if path.is_dir() else path.parent
        while not target.exists() and target != target.parent:
            target = target.parent
        if not target.exists():
            target = Path(self._default_output_dir)
        if target.exists():
            if os.name == "nt":
                os.startfile(str(target))
            else:
                subprocess.Popen(["xdg-open", str(target)])
