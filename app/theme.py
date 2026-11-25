"""Dark-themed Qt stylesheet for YT-DLP-GUI."""

from __future__ import annotations

import sys
from pathlib import Path

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    _ASSETS_DIR = Path(sys._MEIPASS) / "app" / "assets"
else:
    _ASSETS_DIR = Path(__file__).resolve().parent / "assets"
_CHEVRON_DOWN = (_ASSETS_DIR / "chevron_down.svg").as_posix()
_CHECK_ICON = (_ASSETS_DIR / "check.svg").as_posix()

DARK_STYLESHEET = f"""
QMainWindow, QDialog, QWidget {{
    background-color: #1E1E1E;
    color: #E6E6E6;
    font-family: "Segoe UI", "Meiryo UI", "Microsoft YaHei UI", sans-serif;
    font-size: 13px;
}}

/* Tabs */
QTabWidget::pane {{
    border: 1px solid #383838;
    background-color: #1E1E1E;
    top: -1px;
}}

QTabBar::tab {{
    background-color: #252526;
    color: #B0B0B0;
    border: 1px solid #383838;
    border-bottom: none;
    padding: 7px 18px;
    margin-right: 1px;
    font-size: 13px;
}}

QTabBar::tab:hover {{
    background-color: #2D2D30;
    color: #FFFFFF;
}}

QTabBar::tab:selected {{
    background-color: #1E1E1E;
    color: #FFFFFF;
    border-bottom: 1px solid #1E1E1E;
    font-weight: 600;
}}

/* Inputs */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox {{
    background-color: #252526;
    color: #EAEAEA;
    border: 1px solid #3C3C3C;
    border-radius: 2px;
    padding: 5px 8px;
    selection-background-color: #264F78;
    selection-color: #FFFFFF;
}}

QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus {{
    border: 1px solid #4A9CD6;
}}

QLineEdit:disabled, QComboBox:disabled, QPushButton:disabled {{
    color: #6E6E6E;
    background-color: #222222;
}}

/* ComboBox */
QComboBox {{
    background-color: #252526;
    color: #EAEAEA;
    border: 1px solid #3C3C3C;
    border-radius: 2px;
    padding: 5px 8px;
    min-height: 20px;
}}

QComboBox:hover {{
    border: 1px solid #555555;
}}

QComboBox:focus {{
    border: 1px solid #4A9CD6;
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
}}

QComboBox::down-arrow {{
    image: url({_CHEVRON_DOWN});
    width: 12px;
    height: 12px;
}}

QComboBox QAbstractItemView {{
    background-color: #252526;
    color: #EAEAEA;
    border: 1px solid #454545;
    selection-background-color: #094771;
    selection-color: #FFFFFF;
    outline: 0;
}}

/* Buttons */
QPushButton {{
    background-color: #2D2D30;
    color: #EAEAEA;
    border: 1px solid #444444;
    border-radius: 2px;
    padding: 6px 14px;
    min-height: 20px;
}}

QPushButton:hover {{
    background-color: #3A3A3E;
    border-color: #5A5A5E;
}}

QPushButton:pressed {{
    background-color: #252528;
}}

QPushButton[secondary="true"] {{
    background-color: #252528;
    border-color: #3E3E42;
    color: #D4D4D4;
}}

QPushButton[secondary="true"]:hover {{
    background-color: #323236;
    border-color: #55555A;
    color: #FFFFFF;
}}

QPushButton[compact="true"] {{
    padding: 3px 6px;
    min-height: 16px;
    min-width: 24px;
}}

QPushButton[toggleActive="true"] {{
    background-color: #1F4E79;
    border-color: #4A9CD6;
    color: #FFFFFF;
}}

QPushButton[danger="true"] {{
    background-color: #7A2323;
    border-color: #A83838;
    color: #FFFFFF;
}}

QPushButton[danger="true"]:hover {{
    background-color: #962C2C;
}}

QPushButton[iconOnly="true"] {{
    padding: 4px;
    min-width: 30px;
    max-width: 34px;
}}

/* CheckBox */
QCheckBox {{
    spacing: 8px;
    color: #E6E6E6;
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid #555555;
    border-radius: 2px;
    background-color: #252526;
}}

QCheckBox::indicator:hover {{
    border-color: #7A7A7A;
}}

QCheckBox::indicator:checked {{
    background-color: #2E78B7;
    border-color: #4A9CD6;
    image: url({_CHECK_ICON});
}}

/* GroupBox */
QGroupBox {{
    border: 1px solid #383838;
    border-radius: 3px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: #CCCCCC;
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    color: #D8D8D8;
}}

/* TableView / TableWidget */
QTableWidget {{
    background-color: #222224;
    alternate-background-color: #262629;
    color: #EAEAEA;
    border: 1px solid #383838;
    gridline-color: #303034;
    selection-background-color: #094771;
    selection-color: #FFFFFF;
}}

QTableWidget::item {{
    padding: 4px 6px;
}}

QHeaderView::section {{
    background-color: #28282B;
    color: #CCCCCC;
    border: none;
    border-right: 1px solid #383838;
    border-bottom: 1px solid #383838;
    padding: 6px 8px;
    font-weight: 600;
}}

/* ProgressBar */
QProgressBar {{
    background-color: #2A2A2D;
    border: 1px solid #3C3C3C;
    border-radius: 2px;
    max-height: 6px;
    text-align: center;
}}

QProgressBar::chunk {{
    background-color: #3A96DD;
    border-radius: 1px;
}}

QProgressBar[tableBar="true"] {{
    max-height: 14px;
    font-size: 11px;
    color: #FFFFFF;
}}

/* ScrollBars */
QScrollBar:vertical {{
    background: #1E1E1E;
    width: 11px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background: #424245;
    min-height: 24px;
    border-radius: 2px;
}}

QScrollBar::handle:vertical:hover {{
    background: #5A5A5E;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: #1E1E1E;
    height: 11px;
    margin: 0px;
}}

QScrollBar::handle:horizontal {{
    background: #424245;
    min-width: 24px;
    border-radius: 2px;
}}

QScrollBar::handle:horizontal:hover {{
    background: #5A5A5E;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* ScrollArea */
QScrollArea {{
    border: none;
    background-color: transparent;
}}

/* Labels */
QLabel[muted="true"] {{
    color: #A6A6A6;
}}

QLabel[statValue="true"] {{
    color: #F0F0F0;
    font-weight: 500;
}}

QLabel[statusOk="true"] {{
    color: #4EC9B0;
}}

QLabel[statusWarn="true"] {{
    color: #DCDCAA;
}}

QLabel[statusErr="true"] {{
    color: #F48771;
}}

/* ToolTip */
QToolTip {{
    background-color: #2D2D30;
    color: #EAEAEA;
    border: 1px solid #4A4A4E;
    padding: 4px 6px;
}}
"""
