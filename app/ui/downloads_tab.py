"""Concurrent downloads queue tab displaying active, queued, and completed jobs."""

from __future__ import annotations

import time

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.constants import (
    DEFAULT_CONCURRENT_DOWNLOADS,
    MAX_CONCURRENT_DOWNLOADS,
    MIN_CONCURRENT_DOWNLOADS,
)
from app.icons import (
    CANCEL_SVG,
    FOLDER_OPEN_SVG,
    PLUS_SVG,
    RETRY_SVG,
    TRASH_SVG,
    svg_icon,
)
from app.models import DownloadJob, format_bytes, format_duration

_COL_VIDEO = 0
_COL_FORMAT = 1
_COL_PROGRESS = 2
_COL_SIZE_SPEED = 3
_COL_STATUS = 4
_COL_ACTIONS = 5

_UI_THROTTLE_SECS = 0.1


def _actions_state_key(status: str) -> str:
    if status == "Done":
        return "done"
    if status in ("Error", "Cancelled"):
        return "retryable"
    return "active"


class DownloadsTab(QWidget):
    """Tab showing multi-download queue table, concurrency limit, and batch actions."""

    batch_add_requested = Signal()
    max_concurrent_changed = Signal(int)
    cancel_job_requested = Signal(str)
    retry_job_requested = Signal(str)
    remove_job_requested = Signal(str)
    open_folder_requested = Signal(str)
    cancel_all_requested = Signal()
    retry_failed_requested = Signal()
    clear_done_requested = Signal()

    def __init__(self, max_concurrent: int = DEFAULT_CONCURRENT_DOWNLOADS, parent=None) -> None:
        super().__init__(parent)
        self._row_by_job: dict[str, int] = {}
        self._bar_by_job: dict[str, QProgressBar] = {}
        self._action_state_by_job: dict[str, str] = {}
        self._last_status_by_job: dict[str, str] = {}
        self._last_title_by_job: dict[str, str] = {}
        self._last_dest_by_job: dict[str, str] = {}
        self._last_fmt_by_job: dict[str, str] = {}
        self._last_paint_by_job: dict[str, float] = {}
        self._mono_font = QFont("Consolas", 9)
        self._mono_font.setStyleHint(QFont.StyleHint.Monospace)
        self._build_ui(max_concurrent)
        self._connect_signals()
        self._sync_empty_state()

    def _build_ui(self, max_concurrent: int) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        layout.addLayout(self._build_toolbar(max_concurrent))

        self.empty_label = QLabel(
            "No downloads yet.\n\n"
            "Click 'Download' or '+ Queue' on the Main tab, or click '+ Add URLs (Batch)' "
            "above to download multiple videos simultaneously."
        )
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setProperty("muted", True)
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label, 1)

        self.table = self._build_table()
        layout.addWidget(self.table, 1)

    def _build_toolbar(self, max_concurrent: int) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(6)

        self.batch_btn = QPushButton(" Add URLs (Batch)")
        self.batch_btn.setIcon(svg_icon(PLUS_SVG, "#E6E6E6", 14))
        self.batch_btn.setIconSize(QSize(14, 14))

        self.max_spin = QSpinBox()
        self.max_spin.setRange(MIN_CONCURRENT_DOWNLOADS, MAX_CONCURRENT_DOWNLOADS)
        self.max_spin.setValue(
            max(MIN_CONCURRENT_DOWNLOADS, min(MAX_CONCURRENT_DOWNLOADS, max_concurrent))
        )
        self.max_spin.setFixedWidth(56)

        self.retry_failed_btn = QPushButton("Retry Failed")
        self.cancel_all_btn = QPushButton("Cancel All")
        self.clear_done_btn = QPushButton("Clear Done")

        bar.addWidget(self.batch_btn)
        bar.addSpacing(8)
        bar.addWidget(QLabel("Max Concurrent:"))
        bar.addWidget(self.max_spin)
        bar.addStretch(1)
        bar.addWidget(self.retry_failed_btn)
        bar.addWidget(self.cancel_all_btn)
        bar.addWidget(self.clear_done_btn)
        return bar

    def _build_table(self) -> QTableWidget:
        table = QTableWidget(0, 6)
        table.setHorizontalHeaderLabels(
            ["Video", "Format", "Progress", "Size / Speed", "Status", "Actions"]
        )
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(34)

        hdr = table.horizontalHeader()
        hdr.setSectionResizeMode(_COL_VIDEO, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(_COL_FORMAT, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(_COL_PROGRESS, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(_COL_SIZE_SPEED, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(_COL_STATUS, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(_COL_ACTIONS, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(_COL_FORMAT, 125)
        table.setColumnWidth(_COL_PROGRESS, 125)
        table.setColumnWidth(_COL_SIZE_SPEED, 215)
        table.setColumnWidth(_COL_STATUS, 185)
        table.setColumnWidth(_COL_ACTIONS, 110)
        return table

    def _connect_signals(self) -> None:
        self.batch_btn.clicked.connect(self.batch_add_requested.emit)
        self.max_spin.valueChanged.connect(self.max_concurrent_changed.emit)
        self.retry_failed_btn.clicked.connect(self.retry_failed_requested.emit)
        self.cancel_all_btn.clicked.connect(self.cancel_all_requested.emit)
        self.clear_done_btn.clicked.connect(self.clear_done_requested.emit)

    def set_max_concurrent(self, value: int) -> None:
        self.max_spin.blockSignals(True)
        self.max_spin.setValue(max(MIN_CONCURRENT_DOWNLOADS, min(MAX_CONCURRENT_DOWNLOADS, value)))
        self.max_spin.blockSignals(False)

    def add_job(self, job: DownloadJob) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self._row_by_job[job.job_id] = row

        for col in (_COL_VIDEO, _COL_FORMAT, _COL_SIZE_SPEED, _COL_STATUS):
            item = QTableWidgetItem()
            if col == _COL_SIZE_SPEED:
                item.setFont(self._mono_font)
            self.table.setItem(row, col, item)

        bar = QProgressBar()
        bar.setProperty("tableBar", True)
        bar.setRange(0, 100)
        bar.setValue(0)
        bar_wrap = QWidget()
        bar_layout = QHBoxLayout(bar_wrap)
        bar_layout.setContentsMargins(6, 4, 6, 4)
        bar_layout.addWidget(bar)
        self._bar_by_job[job.job_id] = bar
        self.table.setCellWidget(row, _COL_PROGRESS, bar_wrap)

        self.update_job(job)
        self._sync_empty_state()

    def update_job(self, job: DownloadJob) -> None:
        row = self._row_by_job.get(job.job_id)
        if row is None:
            return
        action_key = _actions_state_key(job.status)
        prev_action_key = self._action_state_by_job.get(job.job_id)
        prev_status = self._last_status_by_job.get(job.job_id, "")
        now = time.monotonic()
        last_paint = self._last_paint_by_job.get(job.job_id, 0.0)
        p = job.progress
        same_stage = job.status == prev_status or (
            job.status.startswith("Downloading") and prev_status.startswith("Downloading")
        )
        if (
            prev_action_key == action_key
            and same_stage
            and (now - last_paint) < _UI_THROTTLE_SECS
        ):
            return
        self._last_paint_by_job[job.job_id] = now
        self._last_status_by_job[job.job_id] = job.status

        title_item = self.table.item(row, _COL_VIDEO)
        fmt_item = self.table.item(row, _COL_FORMAT)
        size_item = self.table.item(row, _COL_SIZE_SPEED)
        status_item = self.table.item(row, _COL_STATUS)
        if not (title_item and fmt_item and size_item and status_item):
            return

        if (
            self._last_title_by_job.get(job.job_id) != job.title
            or self._last_dest_by_job.get(job.job_id) != job.final_output_path
        ):
            self._last_title_by_job[job.job_id] = job.title
            self._last_dest_by_job[job.job_id] = job.final_output_path
            title_item.setText(job.title)
            title_item.setToolTip(f"{job.title}\n{job.request.url}\n-> {job.final_output_path}")

        if self._last_fmt_by_job.get(job.job_id) != job.format_summary:
            self._last_fmt_by_job[job.job_id] = job.format_summary
            fmt_item.setText(job.format_summary)

        size_txt = format_bytes(p.downloaded_bytes)
        if p.total_bytes > 0:
            size_txt += f" / {format_bytes(p.total_bytes)}"
        if p.speed_bytes > 0:
            size_txt += f"  ({format_bytes(p.speed_bytes)}/s)"
        elif job.elapsed_secs > 0:
            size_txt += f"  [{format_duration(job.elapsed_secs)}]"
        size_item.setText(size_txt)

        status_item.setText(job.status)
        if job.error_message:
            status_item.setToolTip(job.error_message)

        bar = self._bar_by_job.get(job.job_id)
        if bar is not None:
            bar.setValue(round(p.percent))

        if prev_action_key != action_key:
            self._action_state_by_job[job.job_id] = action_key
            self.table.setCellWidget(row, _COL_ACTIONS, self._build_actions_widget(job))

    def remove_job(self, job_id: str) -> None:
        row = self._row_by_job.pop(job_id, None)
        self._bar_by_job.pop(job_id, None)
        self._action_state_by_job.pop(job_id, None)
        self._last_status_by_job.pop(job_id, None)
        self._last_title_by_job.pop(job_id, None)
        self._last_dest_by_job.pop(job_id, None)
        self._last_fmt_by_job.pop(job_id, None)
        self._last_paint_by_job.pop(job_id, None)
        if row is None:
            return
        self.table.removeRow(row)
        self._row_by_job = {
            jid: (idx - 1 if idx > row else idx)
            for jid, idx in self._row_by_job.items()
        }
        self._sync_empty_state()

    def _build_actions_widget(self, job: DownloadJob) -> QWidget:
        box = QWidget()
        row_layout = QHBoxLayout(box)
        row_layout.setContentsMargins(4, 2, 4, 2)
        row_layout.setSpacing(4)

        is_terminal = job.status in ("Done", "Error", "Cancelled")
        if not is_terminal:
            cancel_btn = self._action_btn(CANCEL_SVG, "Cancel download")
            cancel_btn.clicked.connect(lambda: self.cancel_job_requested.emit(job.job_id))
            row_layout.addWidget(cancel_btn)
        else:
            if job.status in ("Error", "Cancelled"):
                retry_btn = self._action_btn(RETRY_SVG, "Retry download")
                retry_btn.clicked.connect(lambda: self.retry_job_requested.emit(job.job_id))
                row_layout.addWidget(retry_btn)
            if job.status == "Done":
                open_btn = self._action_btn(FOLDER_OPEN_SVG, "Open output folder")
                open_btn.clicked.connect(lambda: self.open_folder_requested.emit(job.job_id))
                row_layout.addWidget(open_btn)
            rem_btn = self._action_btn(TRASH_SVG, "Remove from list")
            rem_btn.clicked.connect(lambda: self.remove_job_requested.emit(job.job_id))
            row_layout.addWidget(rem_btn)

        row_layout.addStretch(1)
        return box

    def _action_btn(self, svg: str, tooltip: str) -> QPushButton:
        btn = QPushButton()
        btn.setProperty("compact", True)
        btn.setIcon(svg_icon(svg, "#E6E6E6", 13))
        btn.setIconSize(QSize(13, 13))
        btn.setToolTip(tooltip)
        return btn

    def _sync_empty_state(self) -> None:
        has_rows = self.table.rowCount() > 0
        self.empty_label.setVisible(not has_rows)
        self.table.setVisible(has_rows)
