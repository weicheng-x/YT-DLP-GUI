"""Options tab for executable paths, default output, app behavior, and activity log."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.constants import (
    CONTAINERS,
    DEFAULT_FILENAME_TEMPLATE,
    LOG_FLUSH_INTERVAL_MS,
    MAX_LOG_LINES,
)
from app.icons import REFRESH_SVG, svg_icon
from app.services.workers import ToolProbeWorker


class OptionsTab(QWidget):
    """Application settings tab with asynchronous binary detection and activity log."""

    settings_changed = Signal()
    update_ytdlp_requested = Signal()
    always_on_top_toggled = Signal(bool)
    clipboard_monitor_toggled = Signal(bool)
    default_container_changed = Signal(str)

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self._config = config
        self._probe_worker: ToolProbeWorker | None = None
        self._pending_logs: list[str] = []
        self._log_timer = QTimer(self)
        self._log_timer.setSingleShot(True)
        self._log_timer.setInterval(LOG_FLUSH_INTERVAL_MS)
        self._log_timer.timeout.connect(self._flush_logs)
        self._build_ui()
        self.load_from_config(config)
        self._connect_signals()
        self.refresh_detected_tools()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(10)

        layout.addWidget(self._build_executables_group())
        layout.addWidget(self._build_output_group())
        layout.addWidget(self._build_behavior_group())
        layout.addWidget(self._build_log_group())

        scroll.setWidget(content)
        outer.addWidget(scroll)

    def _build_executables_group(self) -> QGroupBox:
        exe_grp = QGroupBox("Executable Paths (leave blank to auto-detect from app folder / PATH)")
        exe_form = QFormLayout(exe_grp)
        exe_form.setSpacing(8)

        self.ytdlp_edit, self.ytdlp_status = self._add_path_row(
            exe_form, "yt-dlp:", "Auto-detect yt-dlp", "Select yt-dlp executable"
        )
        self.ffmpeg_edit, self.ffmpeg_status = self._add_path_row(
            exe_form, "ffmpeg:", "Auto-detect ffmpeg (needed for merging streams)", "Select ffmpeg executable"
        )
        self.aria2c_edit, self.aria2c_status = self._add_path_row(
            exe_form, "aria2c:", "Auto-detect aria2c (optional fast downloader)", "Select aria2c executable"
        )

        btn_row = QHBoxLayout()
        self.detect_btn = QPushButton(" Re-detect Tools")
        self.detect_btn.setIcon(svg_icon(REFRESH_SVG, "#E6E6E6", 14))
        self.update_btn = QPushButton("Update yt-dlp")
        self.update_status_lbl = QLabel("")
        self.update_status_lbl.setProperty("muted", True)
        btn_row.addWidget(self.detect_btn)
        btn_row.addWidget(self.update_btn)
        btn_row.addWidget(self.update_status_lbl, 1)
        exe_form.addRow("", btn_row)
        return exe_grp

    def _build_output_group(self) -> QGroupBox:
        out_grp = QGroupBox("Default Output")
        out_form = QFormLayout(out_grp)
        out_form.setSpacing(8)

        dir_row = QHBoxLayout()
        dir_row.setContentsMargins(0, 0, 0, 0)
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setPlaceholderText("Auto (System Downloads)")
        self.output_dir_browse = QPushButton("Browse")
        dir_row.addWidget(self.output_dir_edit, 1)
        dir_row.addWidget(self.output_dir_browse)
        out_form.addRow("Download Folder:", dir_row)

        self.use_temp_dir_chk = QCheckBox(
            "Stage downloads & post-processing in fast temp folder (recommended for HDD)"
        )
        out_form.addRow("", self.use_temp_dir_chk)

        temp_row = QHBoxLayout()
        temp_row.setContentsMargins(0, 0, 0, 0)
        self.temp_dir_edit = QLineEdit()
        self.temp_dir_edit.setPlaceholderText("Auto (System Temp on SSD)")
        self.temp_dir_browse = QPushButton("Browse")
        temp_row.addWidget(self.temp_dir_edit, 1)
        temp_row.addWidget(self.temp_dir_browse)
        out_form.addRow("Temp Staging Folder:", temp_row)

        self.template_edit = QLineEdit()
        self.template_edit.setPlaceholderText(DEFAULT_FILENAME_TEMPLATE)
        out_form.addRow("Filename Template:", self.template_edit)

        self.default_container_combo = QComboBox()
        self.default_container_combo.addItems(list(CONTAINERS))
        self.default_container_combo.setFixedWidth(120)
        out_form.addRow("Default Container:", self.default_container_combo)
        return out_grp

    def _build_behavior_group(self) -> QGroupBox:
        beh_grp = QGroupBox("Behavior")
        beh_layout = QVBoxLayout(beh_grp)
        beh_layout.setSpacing(6)

        self.monitor_clip_chk = QCheckBox("Monitor clipboard for video URLs")
        self.auto_analyze_chk = QCheckBox("Automatically run Analyze when a URL is copied")
        self.always_on_top_chk = QCheckBox("Keep window always on top")

        beh_layout.addWidget(self.monitor_clip_chk)
        beh_layout.addWidget(self.auto_analyze_chk)
        beh_layout.addWidget(self.always_on_top_chk)
        return beh_grp

    def _build_log_group(self) -> QGroupBox:
        log_grp = QGroupBox("Activity Log")
        log_layout = QVBoxLayout(log_grp)
        log_layout.setSpacing(6)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(MAX_LOG_LINES)
        self.log_view.setMinimumHeight(140)
        mono = QFont("Consolas", 9)
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.log_view.setFont(mono)
        log_layout.addWidget(self.log_view)

        log_btns = QHBoxLayout()
        self.copy_log_btn = QPushButton("Copy Log")
        self.clear_log_btn = QPushButton("Clear Log")
        log_btns.addStretch(1)
        log_btns.addWidget(self.copy_log_btn)
        log_btns.addWidget(self.clear_log_btn)
        log_layout.addLayout(log_btns)
        return log_grp

    def _add_path_row(
        self, form: QFormLayout, label: str, placeholder: str, dialog_title: str
    ) -> tuple[QLineEdit, QLabel]:
        col = QVBoxLayout()
        col.setSpacing(2)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        edit = QLineEdit()
        edit.setPlaceholderText(placeholder)
        browse_btn = QPushButton("Browse")
        browse_btn.clicked.connect(lambda: self._browse_exe(edit, dialog_title))
        row.addWidget(edit, 1)
        row.addWidget(browse_btn)

        status_lbl = QLabel("")
        status_lbl.setProperty("muted", True)
        status_lbl.setWordWrap(True)
        col.addLayout(row)
        col.addWidget(status_lbl)

        form.addRow(label, col)
        return edit, status_lbl

    def _connect_signals(self) -> None:
        self.detect_btn.clicked.connect(self.refresh_detected_tools)
        self.update_btn.clicked.connect(self.update_ytdlp_requested.emit)
        self.output_dir_browse.clicked.connect(self._browse_output_dir)
        self.use_temp_dir_chk.toggled.connect(self._on_use_temp_dir_toggled)
        self.temp_dir_browse.clicked.connect(self._browse_temp_dir)
        self.temp_dir_edit.editingFinished.connect(self.settings_changed.emit)

        for edit in (self.ytdlp_edit, self.ffmpeg_edit, self.aria2c_edit):
            edit.editingFinished.connect(self._on_exe_changed)

        self.output_dir_edit.editingFinished.connect(self.settings_changed.emit)
        self.template_edit.editingFinished.connect(self.settings_changed.emit)
        self.default_container_combo.currentTextChanged.connect(self._on_container_changed)

        self.monitor_clip_chk.toggled.connect(self._on_monitor_toggled)
        self.auto_analyze_chk.toggled.connect(lambda _v: self.settings_changed.emit())
        self.always_on_top_chk.toggled.connect(self._on_top_toggled)

        self.clear_log_btn.clicked.connect(self._clear_logs)
        self.copy_log_btn.clicked.connect(self._copy_logs)

    def load_from_config(self, cfg: AppConfig) -> None:
        self.ytdlp_edit.setText(cfg.ytdlp_path)
        self.ffmpeg_edit.setText(cfg.ffmpeg_path)
        self.aria2c_edit.setText(cfg.aria2c_path)
        self.output_dir_edit.setText(cfg.default_output_dir)
        self.use_temp_dir_chk.setChecked(cfg.use_temp_dir)
        self.temp_dir_edit.setText(cfg.temp_dir)
        self._update_temp_dir_controls(cfg.use_temp_dir)
        self.template_edit.setText(cfg.filename_template)
        idx = self.default_container_combo.findText(cfg.default_container)
        self.default_container_combo.setCurrentIndex(max(0, idx))
        self.monitor_clip_chk.setChecked(cfg.monitor_clipboard)
        self.auto_analyze_chk.setChecked(cfg.auto_analyze_clipboard)
        self.always_on_top_chk.setChecked(cfg.always_on_top)

    def save_to_config(self, cfg: AppConfig) -> None:
        cfg.ytdlp_path = self.ytdlp_edit.text().strip()
        cfg.ffmpeg_path = self.ffmpeg_edit.text().strip()
        cfg.aria2c_path = self.aria2c_edit.text().strip()
        cfg.default_output_dir = self.output_dir_edit.text().strip()
        cfg.use_temp_dir = self.use_temp_dir_chk.isChecked()
        cfg.temp_dir = self.temp_dir_edit.text().strip()
        cfg.filename_template = self.template_edit.text().strip() or DEFAULT_FILENAME_TEMPLATE
        cfg.default_container = self.default_container_combo.currentText()
        cfg.monitor_clipboard = self.monitor_clip_chk.isChecked()
        cfg.auto_analyze_clipboard = self.auto_analyze_chk.isChecked()
        cfg.always_on_top = self.always_on_top_chk.isChecked()

    def set_clipboard_monitor_state(self, enabled: bool) -> None:
        self.monitor_clip_chk.blockSignals(True)
        self.monitor_clip_chk.setChecked(enabled)
        self.monitor_clip_chk.blockSignals(False)

    def set_default_container(self, container: str) -> None:
        idx = self.default_container_combo.findText(container)
        if idx >= 0:
            self.default_container_combo.blockSignals(True)
            self.default_container_combo.setCurrentIndex(idx)
            self.default_container_combo.blockSignals(False)

    def refresh_detected_tools(self) -> None:
        self.save_to_config(self._config)
        for lbl in (self.ytdlp_status, self.ffmpeg_status, self.aria2c_status):
            lbl.setText("Detecting...")
            lbl.setProperty("statusOk", False)
            lbl.setProperty("statusWarn", False)
            lbl.setProperty("statusErr", False)
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)

        if self._probe_worker and self._probe_worker.isRunning():
            return
        self._probe_worker = ToolProbeWorker(
            self._config.resolved_ytdlp(),
            self._config.resolved_ffmpeg(),
            self._config.resolved_aria2c(),
            self,
        )
        self._probe_worker.probed.connect(self._on_tools_probed)
        self._probe_worker.start()

    def wait_for_probes(self, timeout_ms: int = 2000) -> None:
        if self._probe_worker and self._probe_worker.isRunning():
            self._probe_worker.wait(timeout_ms)

    def _on_tools_probed(self, results: dict[str, tuple[str, str]]) -> None:
        self._probe_worker = None
        ytdlp_path, ytdlp_ver = results.get("ytdlp", ("", ""))
        ffmpeg_path, ffmpeg_ver = results.get("ffmpeg", ("", ""))
        aria_path, aria_ver = results.get("aria2c", ("", ""))
        self._set_tool_status(self.ytdlp_status, ytdlp_path, ytdlp_ver, required=True)
        self._set_tool_status(self.ffmpeg_status, ffmpeg_path, ffmpeg_ver, required=False)
        self._set_tool_status(self.aria2c_status, aria_path, aria_ver, required=False)

    def _set_tool_status(
        self, label: QLabel, resolved: str, version: str, required: bool
    ) -> None:
        if resolved:
            ver_short = version[:50] if version else ""
            txt = f"Detected: {resolved}" + (f"  [{ver_short}]" if ver_short else "")
            label.setText(txt)
            label.setProperty("statusOk", True)
            label.setProperty("statusWarn", False)
            label.setProperty("statusErr", False)
        else:
            label.setText(
                "Not found — install or select executable path"
                if required
                else "Not detected (optional)"
            )
            label.setProperty("statusOk", False)
            label.setProperty("statusWarn", not required)
            label.setProperty("statusErr", required)
        label.style().unpolish(label)
        label.style().polish(label)

    def append_log(self, line: str) -> None:
        self._pending_logs.append(line)
        if not self._log_timer.isActive():
            self._log_timer.start()

    def _flush_logs(self) -> None:
        if not self._pending_logs:
            return
        batch = "\n".join(self._pending_logs)
        self._pending_logs.clear()
        self.log_view.appendPlainText(batch)

    def _clear_logs(self) -> None:
        self._pending_logs.clear()
        self._log_timer.stop()
        self.log_view.clear()

    def _copy_logs(self) -> None:
        self._flush_logs()
        QApplication.clipboard().setText(self.log_view.toPlainText())

    def set_updating_ytdlp(self, busy: bool, status_text: str = "") -> None:
        self.update_btn.setEnabled(not busy)
        if status_text:
            self.update_status_lbl.setText(status_text)

    def _on_exe_changed(self) -> None:
        self.refresh_detected_tools()
        self.settings_changed.emit()

    def _on_container_changed(self, container: str) -> None:
        self.default_container_changed.emit(container)
        self.settings_changed.emit()

    def _on_monitor_toggled(self, checked: bool) -> None:
        self.clipboard_monitor_toggled.emit(checked)
        self.settings_changed.emit()

    def _on_top_toggled(self, checked: bool) -> None:
        self.always_on_top_toggled.emit(checked)
        self.settings_changed.emit()

    def _browse_exe(self, target_edit: QLineEdit, title: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, title, target_edit.text(), "Executables (*.exe);;All Files (*.*)"
        )
        if path:
            target_edit.setText(path)
            self._on_exe_changed()

    def _on_use_temp_dir_toggled(self, checked: bool) -> None:
        self._update_temp_dir_controls(checked)
        self.settings_changed.emit()

    def _update_temp_dir_controls(self, enabled: bool) -> None:
        self.temp_dir_edit.setEnabled(enabled)
        self.temp_dir_browse.setEnabled(enabled)

    def _browse_temp_dir(self) -> None:
        start_dir = self.temp_dir_edit.text().strip() or self._config.resolved_temp_dir()
        folder = QFileDialog.getExistingDirectory(
            self, "Select Fast Temp Staging Folder", start_dir
        )
        if folder:
            self.temp_dir_edit.setText(folder)
            self.settings_changed.emit()

    def _browse_output_dir(self) -> None:
        start_dir = self.output_dir_edit.text().strip() or self._config.resolved_output_dir()
        folder = QFileDialog.getExistingDirectory(
            self, "Select Default Download Folder", start_dir
        )
        if folder:
            self.output_dir_edit.setText(folder)
            self.settings_changed.emit()
