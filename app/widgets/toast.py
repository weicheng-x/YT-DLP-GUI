"""Non-intrusive floating in-app toast banner anchored near the bottom of a window."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget


class ToastBanner(QFrame):
    """Floating bottom-anchored toast that auto-dismisses and never steals focus."""

    action_clicked = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setObjectName("toastBanner")
        self.setStyleSheet(
            "QFrame#toastBanner {"
            "  background-color: #252528;"
            "  border: 1px solid #4A9CD6;"
            "  border-radius: 4px;"
            "}"
            "QLabel#toastMsg {"
            "  color: #EAEAEA;"
            "  background: transparent;"
            "  border: none;"
            "}"
            "QPushButton#toastAction {"
            "  background: transparent;"
            "  border: none;"
            "  color: #4FC1FF;"
            "  font-weight: 600;"
            "  padding: 2px 6px;"
            "}"
            "QPushButton#toastAction:hover {"
            "  color: #8CD6FF;"
            "  text-decoration: underline;"
            "}"
            "QPushButton#toastClose {"
            "  background: transparent;"
            "  border: none;"
            "  color: #A6A6A6;"
            "  padding: 2px 4px;"
            "  min-width: 18px;"
            "}"
            "QPushButton#toastClose:hover {"
            "  color: #FFFFFF;"
            "}"
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 8, 10, 8)
        row.setSpacing(10)

        self._msg_lbl = QLabel("")
        self._msg_lbl.setObjectName("toastMsg")
        self._action_btn = QPushButton("View Queue")
        self._action_btn.setObjectName("toastAction")
        self._action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._action_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._close_btn = QPushButton("×")
        self._close_btn.setObjectName("toastClose")
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        row.addWidget(self._msg_lbl)
        row.addWidget(self._action_btn)
        row.addWidget(self._close_btn)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

        self._action_btn.clicked.connect(self._on_action)
        self._close_btn.clicked.connect(self.hide)
        self.hide()

    def _on_action(self) -> None:
        self._timer.stop()
        self.hide()
        self.action_clicked.emit()

    def show_toast(
        self,
        message: str,
        action_text: str = "View Queue",
        duration_ms: int = 4000,
    ) -> None:
        self._msg_lbl.setText(message)
        self._action_btn.setText(action_text)
        self._action_btn.setVisible(bool(action_text))
        self.adjustSize()
        self.reposition()
        self.raise_()
        self.show()
        self._timer.start(duration_ms)

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.adjustSize()
        x = max(12, (parent.width() - self.width()) // 2)
        y = max(12, parent.height() - self.height() - 18)
        self.move(x, y)
