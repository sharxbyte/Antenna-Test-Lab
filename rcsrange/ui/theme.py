"""Colours and style for the dark and light themes."""
from __future__ import annotations

from PySide6.QtGui import QColor

DARK = dict(window="#14181d", panel="#1c2229", text="#e4e9ee", muted="#9aa7b4", accent="#4da3ff", on_accent="#0b1219",
            detected="#3ecf8e", weak="#f0b429", outside="#7aa2d6", hidden="#77838f", error="#ff6b6b",
            line="#2f3842", field="#12161b", hover="#27303a",
            sky="#10151b", sky_top="#1b2530", land="#3d4a3f", high="#8b8f86", seabed="#23384a", sea="#2a6a94", grid="#55636f",
            mesh="#8fa1b3", pick="#ff4fa3", edge="#2b343d", seen="#ffe14d", launch="#5b8def", hit="#ff9f43", shutdown="#ff4d4d", grounded="#c8a27a", cleared="#a3e635", objective="#e8e8ff", s1="#338ced", s2="#e76624", s3="#00a888", s4="#a45fd6", s5="#e0b400")
LIGHT = dict(window="#f4f6f8", panel="#ffffff", text="#1b2229", muted="#55616d", accent="#0b66c3", on_accent="#ffffff",
             detected="#13804f", weak="#8f6200", outside="#3f6da3", hidden="#6a7580", error="#c02f2f",
             line="#d3dae0", field="#ffffff", hover="#e6ebf0",
             sky="#e9eef2", sky_top="#cddbe6", land="#a9b89b", high="#d9d5c8", seabed="#8aa5b5", sea="#5aa0c8", grid="#7c8a96",
             mesh="#a9b7c4", pick="#c8006a", edge="#5d6a76", seen="#b38f00", launch="#2457c5", hit="#c25e00", shutdown="#c42626", grounded="#7a5230", cleared="#4d7c0f", objective="#4b4b8f", s1="#257de0", s2="#f47230", s3="#00b894", s4="#8e3fc7", s5="#d1a500")
# one colour per layer stack and per layer, readable on both backgrounds
SERIES = ["#8fa1b3", "#4a90d9", "#d98a3d", "#4fae7b", "#b56bc0", "#c9a227", "#cf5c5c", "#4fb0b5"]
STATE_KEYS = ["seen", "weak", "hidden", "outside", "line"]

_current = dict(DARK, name="dark")


def set_theme(name):
    _current.clear()
    _current.update(DARK if name == "dark" else LIGHT, name=name)


def c(key):
    return _current[key]


def name():
    return _current["name"]


def q(key, alpha=255):
    x = QColor(_current.get(key, key))
    x.setAlpha(alpha)
    return x


def rgb(key):
    x = QColor(_current.get(key, key))
    return x.redF(), x.greenF(), x.blueF()


def stylesheet():
    t = _current
    return f"""
* {{ font-family: "Segoe UI"; font-size: 10pt; }}
QWidget {{ color: {t['text']}; }}
QMainWindow {{ background: {t['window']}; }}
QToolTip {{ background: {t['panel']}; color: {t['text']}; border: 1px solid {t['line']}; padding: 4px; }}
#panel, QScrollArea, QDialog {{ background: {t['panel']}; }}
#topbar, #bottombar {{ background: {t['panel']}; }}
#topbar {{ border-bottom: 1px solid {t['line']}; }} #bottombar {{ border-top: 1px solid {t['line']}; }}
QLabel#muted {{ color: {t['muted']}; }} QLabel#warn {{ color: {t['weak']}; }}
QLabel#head {{ font-weight: 600; padding-top: 8px; }}
QLabel#big {{ font-size: 18pt; font-weight: 600; }}
QPushButton, QToolButton {{ background: {t['hover']}; border: 1px solid {t['line']}; border-radius: 4px; padding: 5px 10px; }}
QPushButton:hover, QToolButton:hover {{ border-color: {t['accent']}; }}
QPushButton:pressed, QPushButton:checked, QToolButton:checked {{ background: {t['accent']}; color: {t['on_accent']}; border-color: {t['accent']}; }}
QPushButton:focus, QToolButton:focus, QComboBox:focus, QAbstractSpinBox:focus, QLineEdit:focus {{ border-color: {t['accent']}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {t['hidden']}; }}
QPushButton#primary {{ background: {t['accent']}; color: {t['on_accent']}; font-weight: 600; }}
QPushButton#primary:disabled {{ background: {t['hover']}; color: {t['hidden']}; }}
QPushButton#tab {{ background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0; padding: 9px 16px; color: {t['muted']}; }}
QPushButton#tab:hover {{ color: {t['text']}; }}
QPushButton#tab:checked {{ color: {t['text']}; border-bottom: 2px solid {t['accent']}; font-weight: 600; background: transparent; }}
QLineEdit, QAbstractSpinBox, QComboBox {{ background: {t['field']}; border: 1px solid {t['line']}; border-radius: 4px; padding: 4px 6px; selection-background-color: {t['accent']}; selection-color: {t['on_accent']}; }}
QComboBox QAbstractItemView, QMenu, QListWidget, QTreeWidget, QTableWidget {{ background: {t['field']}; border: 1px solid {t['line']}; selection-background-color: {t['accent']}; selection-color: {t['on_accent']}; outline: 0; }}
QMenu::item {{ padding: 5px 24px; }} QMenu::item:selected {{ background: {t['accent']}; color: {t['on_accent']}; }}
QMenu::item:disabled {{ color: {t['hidden']}; }} QMenu::separator {{ height: 1px; background: {t['line']}; margin: 4px 8px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QListWidget::item {{ padding: 5px 6px; }} QTreeWidget::item {{ padding: 3px 4px; }}
QHeaderView::section {{ background: {t['panel']}; color: {t['muted']}; border: none; border-bottom: 1px solid {t['line']}; padding: 5px; }}
QTableWidget {{ gridline-color: {t['line']}; }}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }} QScrollBar::handle:vertical {{ background: {t['line']}; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }} QScrollBar::handle:horizontal {{ background: {t['line']}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QProgressBar {{ background: {t['field']}; border: 1px solid {t['line']}; border-radius: 4px; height: 10px; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 3px; }}
QSplitter::handle {{ background: {t['line']}; }}
QSlider::groove:horizontal {{ height: 4px; background: {t['line']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {t['accent']}; width: 14px; margin: -5px 0; border-radius: 7px; }}
"""
