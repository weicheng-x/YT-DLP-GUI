"""Three invariant columns. Every status uses the same two text baselines."""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QPersistentModelIndex,
    QRect,
    Qt,
)
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from app.models import DownloadJob, JobState, format_bytes, format_duration
from app.theme import ERROR, LIGHT, MINT, MUTED, PANEL, WARNING

ROOT_INDEX = QModelIndex()
ROW_HEIGHT = 72
ACTION_WIDTH = 162
FIRST_BASELINE = 27
SECOND_BASELINE = 49
INDENT = 16
ROLE = Qt.ItemDataRole.UserRole


@dataclass(frozen=True)
class Row:
    title: str
    details: str
    status: str
    description: str
    color: str
    action: str
    verb: str
    progress: float | None = None


def row_for(job: DownloadJob) -> Row:
    p = job.progress
    details = job.format_summary
    title = Path(job.final_output_path).name if job.final_output_path else job.title
    elapsed = format_duration(job.elapsed_secs)
    state = job.status
    if state == JobState.QUEUED:
        return Row(title, details, "Queued", "Waiting for a slot", LIGHT, "Cancel", "cancel")
    if state == JobState.CANCELLING:
        return Row(
            title, details, "Cancelling", "Stopping the current step", WARNING, "Details", "details"
        )
    if state == JobState.RUNNING:
        bar = None
        status = p.status.rstrip(".")
        secondary = [elapsed]
        if status.startswith("Downloading"):
            status = p.stream_stage or "Downloading"
            if p.total_bytes > 0 or p.fragment_count > 0 or p.percent > 0:
                bar = p.percent
                status += f"  ·  {p.percent:.0f}%"
            if p.speed_bytes > 0:
                secondary.insert(0, format_bytes(p.speed_bytes) + "/s")
            if p.total_bytes:
                secondary.insert(0, format_bytes(p.total_bytes))
            elif p.fragment_count:
                secondary.insert(0, f"{p.fragment_index}/{p.fragment_count} parts")
            elif p.downloaded_bytes:
                secondary.insert(0, format_bytes(p.downloaded_bytes))
        return Row(title, details, status, "  ·  ".join(secondary), LIGHT, "Cancel", "cancel", bar)
    if state == JobState.SKIPPED:
        return Row(title, details, "Skipped", "Existing file kept", MUTED, "Folder", "folder")
    if state in (JobState.FAILED, JobState.CANCELLED):
        failed = state == JobState.FAILED
        action = "Capture again" if job.request.captured else "Retry"
        verb = "capture" if job.request.captured else "retry"
        return Row(
            title,
            details,
            "Failed" if failed else "Cancelled",
            job.error_message if failed else "Stopped by you",
            ERROR if failed else MUTED,
            action,
            verb,
        )
    if state == JobState.WARNING:
        return Row(
            title, details, "Saved with warnings", job.error_message, WARNING, "Details", "details"
        )
    folder = Path(job.final_output_path).parent
    return Row(
        title,
        details,
        "Completed",
        "Saved in " + (folder.name or str(folder)),
        MINT,
        "Open folder",
        "folder",
    )


class QueueModel(QAbstractTableModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.jobs: list[DownloadJob] = []
        self.rows: list[Row] = []
        self.lookup: dict[str, int] = {}

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = ROOT_INDEX) -> int:
        return 0 if parent.isValid() else len(self.jobs)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = ROOT_INDEX) -> int:
        return 0 if parent.isValid() else 3

    def data(
        self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        row = self.rows[index.row()]
        if role == ROLE:
            return row
        message = (
            row.title + "\n" + row.details,
            row.status + "\n" + row.description,
            row.action + "  ·  More actions",
        )[index.column()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return message
        if role == Qt.ItemDataRole.ToolTipRole:
            return "<qt>" + escape(message).replace("\n", "<br>") + "</qt>"
        return None

    def add(self, job: DownloadJob) -> None:
        i = len(self.jobs)
        self.beginInsertRows(QModelIndex(), i, i)
        self.lookup[job.job_id] = i
        self.jobs.append(job)
        self.rows.append(row_for(job))
        self.endInsertRows()

    def update_job(self, job: DownloadJob) -> None:
        i = self.lookup.get(job.job_id)
        if i is None:
            return
        row = row_for(job)
        if self.rows[i] != row:
            self.rows[i] = row
            self.jobs[i] = job
            self.dataChanged.emit(self.index(i, 0), self.index(i, 2))

    def remove(self, key: str) -> None:
        i = self.lookup.pop(key)
        self.beginRemoveRows(QModelIndex(), i, i)
        del self.jobs[i]
        del self.rows[i]
        for n in range(i, len(self.jobs)):
            self.lookup[self.jobs[n].job_id] = n
        self.endRemoveRows()


def action_rects(rect: QRect) -> tuple[QRect, QRect]:
    y = rect.y() + (rect.height() - 32) // 2
    return QRect(rect.x() + 6, y, 104, 32), QRect(rect.x() + 116, y, 32, 32)


class QueueDelegate(QStyledItemDelegate):
    """Paint text by baseline. Font metrics, button labels and progress never move a column."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        row = index.data(ROLE)
        if not row:
            return
        rect = option.rect
        painter.save()
        painter.setClipRect(rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.fillRect(rect, QColor("#273b42" if selected else PANEL))
        painter.setPen(QColor("#394451"))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        if index.column() < 2:
            title = index.column() == 0
            if title and selected:
                painter.fillRect(rect.x(), rect.y(), 3, rect.height() - 1, QColor(MINT))
            first, second = (row.title, row.details) if title else (row.status, row.description)
            width = max(1, rect.width() - INDENT - 6)
            x = rect.x() + INDENT
            for text, y, weight, size, color in (
                (first, FIRST_BASELINE, QFont.Weight.DemiBold, 14, LIGHT if title else row.color),
                (second, SECOND_BASELINE, QFont.Weight.Normal, 12, MUTED),
            ):
                font = QFont(option.font)
                font.setPixelSize(size)
                font.setWeight(weight)
                painter.setFont(font)
                painter.setPen(QColor(color))
                elided = painter.fontMetrics().elidedText(
                    " ".join(text.split()), Qt.TextElideMode.ElideRight, width
                )
                painter.drawText(x, rect.y() + y, elided)
            if not title and row.progress is not None:
                painter.fillRect(x, rect.y() + 58, width, 3, QColor("#36434f"))
                painter.fillRect(x, rect.y() + 58, round(width * row.progress / 100), 3, QColor(MINT))
        else:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            font = QFont(option.font)
            font.setPixelSize(13)
            font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(font)
            for area, text in zip(action_rects(rect), (row.action, "•••")):
                painter.setBrush(QColor("#293541" if selected else "#242c35"))
                painter.setPen(QColor("#60817f" if selected else "#4b5869"))
                painter.drawRoundedRect(area, 6, 6)
                painter.setPen(QColor(LIGHT))
                painter.drawText(area, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()
