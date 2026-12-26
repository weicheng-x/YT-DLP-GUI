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

MINT = "#63dfc1"
LIGHT = "#f1f6fb"
MUTED = "#b2c0ce"
WARNING = "#ffcb82"
ERROR = "#ff9d99"
PANEL = "#20252d"
BASE = "#161a20"

DARK_STYLESHEET = """
QWidget {
  font-family:"Segoe UI","Noto Sans","Meiryo UI","Microsoft YaHei UI",sans-serif;
  font-size:13px; color:#f1f6fb;
  selection-color:#0d2722; selection-background-color:#7be7cd;
}
QMainWindow, QDialog, QMessageBox, QWidget#root, QStackedWidget, QWidget#page { background:#161a20 }
QFrame#panel, QFrame#bar { background:#20252d; border:1px solid #374350; border-radius:10px }
QFrame#bar { border-radius:0; border-width:0 0 1px 0 }
QFrame#separator { background:#374350; border:0; max-height:1px; min-height:1px }
QLabel, QCheckBox, QRadioButton { background:transparent }
QLabel#brand { font-size:16px; font-weight:700 }
QLabel#title { font-size:19px; font-weight:700 }
QLabel#heading { font-size:16px; font-weight:700 }
QLabel#field {font-size:13px; font-weight:600}
QLabel#muted { color:#b2c0ce; font-size:12px }
QLabel#accent { color:#63dfc1; font-size:12px; font-weight:600 }
QLabel#warning { color:#ffcb82; font-size:12px }
QLabel#error { color:#ffaaa6; font-size:12px }
QLabel#tip { color:#83ead2; background:#193b36; padding:5px 8px; border-radius:6px; font-size:12px }
QLabel#fileIcon { background:#193b36; border-radius:6px }
QLabel:disabled, QCheckBox:disabled { color:#97a5b3 }
QTabWidget::pane { border:0; background:transparent }
QTabBar { background:transparent; border:0 }
QTabBar::tab {
  color:#becbdb; font-weight:600; background:transparent; padding:10px 13px 9px;
  border:0; border-bottom:3px solid transparent;
}
QTabBar#nav::tab { padding:14px 14px 12px }
QTabBar::tab:hover { background:#29323d; color:#f1f6fb }
QTabBar::tab:selected { color:#f1f6fb; border-bottom:3px solid #63dfc1 }
QTabBar::tab:focus { background:#323f4a }
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QListWidget {
  color:#f4f8fc; background:#1d232b; border:1px solid #4b5869; border-radius:6px;
  padding:5px 9px; min-height:22px;
  placeholder-text-color:#a7b5c5;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QListWidget:focus {
  border:1px solid #63dfc1; background:#222f36
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled { color:#99a8b8; background:#252b33; border-color:#374350 }
QComboBox { padding-right:23px }
QComboBox::drop-down { width:26px; border:0 }
QComboBox::down-arrow {image:url("@arrow"); width:13px; height:13px}
QComboBox QLineEdit { border:none; background:transparent; padding:0; min-height:0 }
QComboBox QAbstractItemView, QMenu {
  padding:4px; color:#f1f6fb; background:#252d37; border:1px solid #526074; outline:0;
  selection-background-color:#305449; selection-color:#edfff9;
}
QComboBox QAbstractItemView::item, QListWidget::item { min-height:26px; padding:2px 5px }
QMenu::item { padding:6px 22px 6px 12px }
QMenu::item:selected, QListWidget::item:selected { background:#305449; color:#effffa }
QMenu::separator {height:1px; background:#44515e; margin:3px}
QMenu::item:disabled { color:#8897a9 }
QPushButton {
  color:#f1f6fb; background:#252d36; border:1px solid #4b5869; border-radius:6px;
  font-size:13px; font-weight:600; padding:5px 11px; min-height:22px;
}
QPushButton:hover { background:#333f4b; border-color:#758495 }
QPushButton:pressed { background:#192129 }
QPushButton:focus { border-color:#77ebcf; color:#e2fff8 }
QPushButton#primary {background:#63dfc1;color:#0c2722;border:1px solid #63dfc1;font-weight:700}
QPushButton#primary:hover {background:#8cebd6;border-color:#a4ffe9}
QPushButton#primary:pressed {background:#47bda4}
QPushButton#primary:focus {border:1px solid #ffffff}
QPushButton#primary:disabled, QPushButton:disabled { background:#28323b;color:#96a6b7;border-color:#374551 }
QPushButton#sniff { color:#77ebcf }
QPushButton#danger { color:#ffaaa6 }
QPushButton#link, QPushButton#plain {
  background:transparent; color:#74e6ca; border:1px solid transparent; padding:1px 3px; min-height:19px;
}
QPushButton#plain { color:#eff5fa }
QPushButton#link:disabled, QPushButton#plain:disabled { color:#7b8b9a }
QPushButton#link:hover, QPushButton#plain:hover { background:#293942; color:#a7f7e5 }
QPushButton#link:focus, QPushButton#plain:focus { border-color:#63dfc1 }
QPushButton#small { padding:3px 8px; min-height:20px }
QCheckBox, QRadioButton { spacing:7px; min-height:20px }
QCheckBox::indicator { width:14px;height:14px;border:1px solid #8292a3;border-radius:3px;background:#1b2028 }
QCheckBox::indicator:checked { background:#63dfc1; border-color:#63dfc1; image:url("@check") }
QCheckBox::indicator:disabled { border-color:#4d5866; background:#333c47 }
QCheckBox::indicator:hover, QCheckBox::indicator:focus { border-color:#b2fff1 }
QScrollArea, QScrollArea > QWidget > QWidget, QScrollArea > QWidget {background:transparent; border:0}
QScrollBar:vertical {background:transparent; width:11px; margin:0 1px}
QScrollBar::handle:vertical {background:#4c5c6d; min-height:30px; border-radius:4px}
QScrollBar::handle:vertical:hover {background:#699084}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent}
QToolTip {color:#f1f6fb; background:#293442; border:1px solid #596778; padding:5px;}
QTableView { border:1px solid #374350; border-radius:8px; background:#20252d; outline:0; gridline-color:#374350 }
QPlainTextEdit#code, QLineEdit#code {font-family:"Cascadia Mono",Consolas,monospace; font-size:13px}
""".replace("@arrow", _CHEVRON_DOWN).replace("@check", _CHECK_ICON)
