"""Downloads, recovery actions and existing-file caption conversion."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QMenu,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from app.icons import CAPTION_SVG, DOWNLOAD_SVG, PLUS_SVG, svg_icon
from app.models import DownloadJob, JobState
from app.services.download_manager import DownloadManager
from app.theme import MINT
from app.ui.controls import button, label
from app.ui.queue_model import (
    ACTION_WIDTH,
    ROW_HEIGHT,
    QueueDelegate,
    QueueModel,
    action_rects,
)


class DownloadTable(QTableView):
    action = Signal(str, str)
    menu = Signal(int, object)

    def __init__(self, model: QueueModel):
        super().__init__()
        self.jobs = model
        self.setAccessibleName("Downloads. Enter for the main action. Shift+F10 for more actions.")
        self.setModel(model)
        self.setItemDelegate(QueueDelegate(self))
        self.setShowGrid(False)
        self.horizontalHeader().hide()
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context)
        self.doubleClicked.connect(self._double_click)
        self._pressed: tuple[str, str] | None = None

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        available = max(0, self.viewport().width() - ACTION_WIDTH)
        left = round(available * 0.54)
        for n, w in enumerate((left, available - left, ACTION_WIDTH)):
            self.setColumnWidth(n, w)

    def _hit(self, point: QPoint) -> tuple[str, str] | None:
        index = self.indexAt(point)
        if not index.isValid() or index.column() != 2:
            return None
        first, more = action_rects(self.visualRect(index))
        key = self.jobs.jobs[index.row()].job_id
        if first.contains(point):
            return key, self.jobs.rows[index.row()].verb
        if more.contains(point):
            return key, "menu"
        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._pressed = (
            self._hit(event.position().toPoint())
            if event.button() == Qt.MouseButton.LeftButton
            else None
        )
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        point = event.position().toPoint()
        hit = self._hit(point)
        super().mouseReleaseEvent(event)
        if hit and hit == self._pressed:
            if hit[1] == "menu":
                self._context(point)
            else:
                self.action.emit(*hit)
        self._pressed = None

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self.viewport().setCursor(
            Qt.CursorShape.PointingHandCursor
            if self._hit(event.position().toPoint())
            else Qt.CursorShape.ArrowCursor
        )
        super().mouseMoveEvent(event)

    def _context(self, point: QPoint) -> None:
        i = self.indexAt(point)
        if i.isValid():
            self.menu.emit(i.row(), self.viewport().mapToGlobal(point))

    def _double_click(self, index: QModelIndex) -> None:
        if index.column() != 2:
            self.action.emit(self.jobs.jobs[index.row()].job_id, "details")

    def keyPressEvent(self, event: QKeyEvent) -> None:
        i = self.currentIndex()
        if i.isValid():
            if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Space):
                self.action.emit(self.jobs.jobs[i.row()].job_id, self.jobs.rows[i.row()].verb)
                return
            if event.key() == Qt.Key.Key_Menu or (
                event.key() == Qt.Key.Key_F10 and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            ):
                self.menu.emit(i.row(), self.viewport().mapToGlobal(self.visualRect(i).center()))
                return
        super().keyPressEvent(event)


class DownloadsTab(QWidget):
    action = Signal(str, str)
    new_download = Signal()

    def __init__(self, manager: DownloadManager):
        super().__init__()
        self.manager = manager
        self.model = QueueModel(self)
        self.table = DownloadTable(self.model)
        self.table.menu.connect(self._menu)
        self.table.action.connect(self.action)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(10)
        row = QHBoxLayout()
        row.addWidget(label("Downloads", "title"))
        row.addStretch(1)
        self.convert = button(
            "Save Windows copy…",
            "",
            CAPTION_SVG,
            tip="Create an MKV with switchable SRT captions from an existing video. Keep the original.",
        )
        self.convert.clicked.connect(lambda: self.action.emit("", "copy"))
        row.addWidget(self.convert)
        self.clear_btn = button(
            "Clear completed",
            tip="Remove completed and skipped entries from this list. Keep the files.",
        )
        self.clear_btn.clicked.connect(manager.clear_finished)
        row.addWidget(self.clear_btn)
        new = button("New download", "primary", PLUS_SVG)
        new.clicked.connect(self.new_download)
        row.addWidget(new)
        layout.addLayout(row)
        status = QHBoxLayout()
        self.summary = label("", "muted")
        status.addWidget(self.summary, 1)
        self.retry_all = button("Retry failed", "link")
        self.retry_all.clicked.connect(lambda: self.action.emit("", "retry_failed"))
        status.addWidget(self.retry_all)
        self.cancel_all = button("Cancel all", "link")
        self.cancel_all.clicked.connect(lambda: self.action.emit("", "cancel_all"))
        status.addWidget(self.cancel_all)
        layout.addLayout(status)
        self.stack = QStackedWidget()
        empty = QWidget()
        empty_box = QVBoxLayout(empty)
        empty_box.addStretch(1)
        logo = label()
        logo.setPixmap(svg_icon(DOWNLOAD_SVG, MINT, 32).pixmap(32, 32))
        for w in [
            logo,
            label("No downloads yet", "heading"),
            label("Paste a link in New download to get started.", "muted"),
        ]:
            empty_box.addWidget(w, alignment=Qt.AlignmentFlag.AlignCenter)
        empty_box.addStretch(1)
        self.stack.addWidget(empty)
        self.stack.addWidget(self.table)
        layout.addWidget(self.stack, 1)
        self.refresh = QTimer(self)
        self.refresh.setSingleShot(True)
        self.refresh.setInterval(60)
        self.refresh.timeout.connect(self._counts)
        self._states: dict[str, JobState] = {}
        manager.job_added.connect(self._add)
        manager.job_updated.connect(self._update)
        manager.job_removed.connect(self._remove)
        for job in manager.jobs_list():
            self._add(job)
        self._counts()

    def _add(self, job: DownloadJob) -> None:
        self.model.add(job)
        self._states[job.job_id] = job.status
        self.refresh.start()

    def _update(self, job: DownloadJob) -> None:
        self.model.update_job(job)
        if self._states.get(job.job_id) != job.status:
            self._states[job.job_id] = job.status
            self.refresh.start()

    def _remove(self, key: str) -> None:
        self.model.remove(key)
        self._states.pop(key, None)
        self.refresh.start()

    def _counts(self) -> None:
        js = self.model.jobs
        self.stack.setCurrentIndex(int(bool(js)))
        active = sum(j.status in (JobState.RUNNING, JobState.CANCELLING) for j in js)
        queued = sum(j.status == JobState.QUEUED for j in js)
        done = sum(j.status == JobState.DONE for j in js)
        attention = sum(j.status in (JobState.WARNING, JobState.FAILED) for j in js)
        verb = "needs" if attention == 1 else "need"
        self.summary.setText(
            f"{active} active   ·   {queued} queued   ·   {attention} {verb} attention   ·   {done} completed"
        )
        self.clear_btn.setEnabled(any(j.status in (JobState.DONE, JobState.SKIPPED) for j in js))
        self.retry_all.setVisible(
            any(j.status == JobState.FAILED and not j.request.captured for j in js)
        )
        self.cancel_all.setVisible(active + queued > 1)

    def _menu(self, row: int, point: QPoint) -> None:
        if row >= len(self.model.jobs):
            return
        job = self.model.jobs[row]
        actions = [("Details…", "details")]
        if job.final_output_path:
            actions.append(("Open containing folder", "folder"))
            if job.request.target_mode in ("combined", "video", "copy"):
                actions.append(("Save Windows copy…", "copy"))
        if job.recovery_dir:
            actions.append(("Show recovery files", "recover"))
        if job.status in (JobState.FAILED, JobState.CANCELLED):
            if job.request.captured:
                actions.append(("Capture again in Firefox", "capture"))
            else:
                actions.extend(
                    [("Retry", "retry"), ("Choose another folder and retry…", "folder_retry")]
                )
        if job.status.terminal:
            actions.append(("Remove from list", "remove"))
        elif job.status != JobState.CANCELLING:
            actions.append(("Cancel download", "cancel"))
        menu = QMenu(self)
        for text, verb in actions:
            menu.addAction(text).setData(verb)
        selected = menu.exec(point)
        if selected:
            self.action.emit(job.job_id, selected.data())
        menu.deleteLater()
