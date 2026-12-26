"""Shared, keyboard-accessible controls for the desktop views."""

from __future__ import annotations

import html
from collections.abc import Iterable

from PySide6.QtCore import QLocale, QSize, Qt
from PySide6.QtGui import QFontMetrics, QResizeEvent, QWheelEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.icons import FOLDER_OPEN_SVG, svg_icon
from app.theme import LIGHT, MINT

PLAYER_HINT = "In Media Player, open Subtitles next to the volume button and select the language. Captions may start off."


def language_name(code: str, title: str = "") -> str:
    """Use names for ISO 639-1 and 639-2 tags. Keep regional variants distinguishable."""
    if title and title.casefold() != code.casefold():
        return title
    if not code or code.lower() == "und":
        return "Unspecified"
    tag = code.replace("_", "-").partition("-")[0]
    language = QLocale.codeToLanguage(tag.lower())
    if language in (QLocale.Language.AnyLanguage, QLocale.Language.C):
        return code
    name = QLocale.languageToString(language)
    return f"{name} ({code})" if tag != code else name


def label(text: str = "", role: str = "", *, wrap: bool = False) -> QLabel:
    w = QLabel()
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setText(text)
    w.setObjectName(role)
    if wrap:
        w.setWordWrap(True)
        w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return w


class ShortLabel(QLabel):
    """Allow long, untrusted titles to shrink without growing the window."""

    def __init__(self, text: str = "", role: str = "", *, middle: bool = False):
        super().__init__()
        self.setObjectName(role)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._mode = Qt.TextElideMode.ElideMiddle if middle else Qt.TextElideMode.ElideRight
        self.setText(text)

    def setText(self, text: str) -> None:
        self.full = " ".join(text.split())
        self.setAccessibleName(self.full)
        self._fit()

    def _fit(self) -> None:
        shown = QFontMetrics(self.font()).elidedText(
            self.full, self._mode, max(1, self.contentsRect().width())
        )
        super().setText(shown)
        self.setToolTip("<qt>" + html.escape(self.full) + "</qt>" if self.full != shown else "")

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()


def button(text: str, role: str = "", svg: str = "", *, tip: str = "") -> QPushButton:
    w = QPushButton(text)
    w.setAutoDefault(False)
    w.setObjectName(role)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    if svg:
        color = MINT if role in ("link", "sniff") else "#0c2722" if role == "primary" else LIGHT
        w.setIcon(svg_icon(svg, color, 16))
        w.setIconSize(QSize(16, 16))
    if tip:
        w.setToolTip(tip)
        if not text:
            w.setAccessibleName(tip)
    return w


class Combo(QComboBox):
    """Size to the layout instead of the longest track. Don't change on scroll."""

    def __init__(self, items: Iterable[tuple[str, str]] = (), name: str = ""):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setView(QListView())
        self.setMaxVisibleItems(12)
        self.setAccessibleName(name)
        for text, value in items:
            self.addItem(text, value)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()

    def showPopup(self) -> None:
        w = self.fontMetrics()
        self.view().setMinimumWidth(
            min(
                560,
                max(
                    [self.width()]
                    + [w.horizontalAdvance(self.itemText(i)) + 38 for i in range(self.count())]
                ),
            )
        )
        super().showPopup()

    def choose(self, value: object, default: int = 0) -> None:
        i = next((n for n in range(self.count()) if self.itemData(n) == value), default)
        self.setCurrentIndex(i)

    def value(self) -> str:
        if self.isEditable() and self.currentText() != self.itemText(self.currentIndex()):
            return self.currentText().strip()
        return str(self.currentData() or "")


def field(text: str, widget: QWidget) -> QWidget:
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(3)
    caption = label(text, "field")
    caption.setBuddy(widget)
    if not widget.accessibleName():
        widget.setAccessibleName(text)
    layout.addWidget(caption)
    layout.addWidget(widget)
    return box


def panel(margin: int = 14, space: int = 10) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("panel")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(space)
    return card, layout


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("separator")
    line.setFixedHeight(1)
    return line


def scroll(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(widget)
    return area


class Browse(QWidget):
    def __init__(
        self, name: str, *, directory: bool = True, filters: str = "", placeholder: str = ""
    ) -> None:
        super().__init__()
        self.setAccessibleName(name)
        self.name = name
        self.directory = directory
        self.filters = filters
        self.edit = QLineEdit()
        self.edit.setAccessibleName(name)
        self.edit.setPlaceholderText(placeholder)
        self.edit.setMinimumWidth(40)
        self.edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFocusProxy(self.edit)
        self.browse = button("", svg=FOLDER_OPEN_SVG, tip="Browse for " + name.lower())
        self.browse.setFixedWidth(38)
        self.browse.clicked.connect(self.choose)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(self.edit, 1)
        row.addWidget(self.browse)

    def choose(self) -> None:
        if self.directory:
            value = QFileDialog.getExistingDirectory(self, self.name, self.text())
        else:
            value = QFileDialog.getOpenFileName(self, self.name, self.text(), self.filters)[0]
        if value:
            self.setText(value)

    def setText(self, text: str) -> None:
        self.edit.setText(text)
        self.edit.setCursorPosition(len(text))

    def text(self) -> str:
        return self.edit.text().strip()
