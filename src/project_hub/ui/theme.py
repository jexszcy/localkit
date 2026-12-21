"""Application palette, stylesheet, and bundled asset lookup."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QIcon, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
_FONT_FAMILY = '"Segoe UI"'

_STYLESHEET = """
QWidget {
    color: #171A33;
    font-family: __FONT__;
    font-size: 14px;
}
QMainWindow, QWidget#appRoot { background-color: #F4F6FC; }
QScrollArea#homeScroll, QScrollArea#jexterSetupScroll, QScrollArea#monitorScroll { background: transparent; border: none; }
QScrollArea#homeScroll > QWidget > QWidget,
QScrollArea#jexterSetupScroll > QWidget > QWidget,
QScrollArea#monitorScroll > QWidget > QWidget { background: transparent; }
QFrame#topBar { background-color: #FFFFFF; border-bottom: 1px solid #E3E6F2; }
QLabel { background: transparent; }
QToolTip { background-color: #171A33; color: #FFFFFF; border: none; padding: 6px 8px; font-size: 12px; }

/* Typography */
QLabel[role="wordmark"] { font-size: 18px; font-weight: 700; color: #171A33; }
QLabel[role="eyebrow"] { font-size: 11px; font-weight: 700; color: #171A33; }
QLabel[role="heroTitle"] { font-size: 40px; font-weight: 700; color: #171A33; }
QLabel[role="heroSubtitle"] { font-size: 16px; color: #4F5478; }
QLabel[role="pageTitle"] { font-size: 19px; font-weight: 700; color: #171A33; }
QLabel[role="cardTitle"] { font-size: 23px; font-weight: 700; color: #171A33; }
QLabel[role="cardBody"] { font-size: 15px; color: #4F5478; }
QLabel[role="sectionLabel"] { font-size: 12px; font-weight: 700; color: #5F6485; }
QLabel[role="panelTitle"] { font-size: 17px; font-weight: 700; color: #171A33; }
QLabel[role="fieldLabel"] { font-size: 12px; font-weight: 700; color: #4F5478; }
QLabel[role="muted"] { font-size: 13px; color: #6C7192; }
QLabel[role="credit"] { font-size: 11px; color: #9A9FBE; }
QLabel[role="hint"] { font-size: 12px; color: #6C7192; }
QLabel[role="summary"] { font-size: 15px; font-weight: 700; color: #171A33; }
QLabel[role="emptyTitle"] { font-size: 20px; font-weight: 700; color: #171A33; }
QLabel[role="emptyBody"] { font-size: 14px; color: #5F6485; }
QLabel[role="placeholderTitle"] { font-size: 18px; font-weight: 700; color: #2B2F52; }
QLabel#iconTile { background-color: #E8EAFD; border-radius: 18px; }
QLabel#plusBadge {
    background-color: #E8EAFD;
    color: #171A33;
    border-radius: 28px;
    font-size: 26px;
    font-weight: 600;
}
QLabel[role="error"] {
    font-size: 13px;
    color: #B42318;
    background-color: #FEF0EE;
    border: 1px solid #F7CBC6;
    border-radius: 9px;
    padding: 9px 12px;
}
QLabel[role="success"] {
    font-size: 13px;
    color: #14703F;
    background-color: #E8F6EE;
    border: 1px solid #BFE3CF;
    border-radius: 9px;
    padding: 9px 12px;
}
QLabel#pillLocal {
    background-color: #171A33;
    color: #FFD43B;
    border: 1px solid #171A33;
    border-radius: 13px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#protoPill {
    background-color: #E8EAFD;
    color: #171A33;
    border: 1px solid #C5C9F4;
    border-radius: 11px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}
QFrame#protoNote {
    background-color: #F3F4FE;
    border: 1px solid #C5C9F4;
    border-radius: 9px;
}
QFrame#protoNote QLabel { color: #171A33; font-size: 13px; }
QLabel#countPill {
    background-color: #EEF0F8;
    color: #4F5478;
    border-radius: 11px;
    padding: 3px 10px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#tagPill {
    background-color: #F8F9FD;
    color: #4F5478;
    border: 1px solid #E3E6F2;
    border-radius: 11px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}

/* Surfaces */
QFrame#card { background-color: #FFFFFF; border: 1px solid #E3E6F2; border-radius: 16px; }
QFrame#listRow { background-color: #FFFFFF; border: 1px solid #E3E6F2; border-radius: 14px; }
QFrame#listRow:hover { background-color: #F6F7FF; border-color: #C5C9F4; }
QLabel[role="rowTitle"] { font-size: 19px; font-weight: 700; color: #171A33; }
QLabel[role="rowNumber"] { font-size: 12px; font-weight: 700; color: #171A33; }
QLabel[role="rowBody"] { font-size: 14px; color: #4F5478; }
QFrame#emptyCard { background-color: #F8F9FD; border: 1px dashed #CBD0E6; border-radius: 16px; }
QFrame#tableFrame { background-color: #FFFFFF; border: 1px solid #E3E6F2; border-radius: 10px; }
QFrame#topDivider { background-color: #E3E6F2; border: none; min-height: 1px; max-height: 1px; }
QFrame#vDivider { background-color: #E3E6F2; border: none; min-width: 1px; max-width: 1px; }

/* Buttons */
QPushButton {
    background-color: #FFFFFF;
    color: #171A33;
    border: 1px solid #CBD0E6;
    border-radius: 10px;
    padding: 9px 16px;
    font-size: 14px;
    font-weight: 600;
}
QPushButton:hover { background-color: #F3F4FE; border-color: #AEB4D4; }
QPushButton:pressed { background-color: #DDE0FB; }
QPushButton:focus { border: 2px solid #4A44D6; padding: 8px 15px; }
QPushButton:disabled { background-color: #EEF0F8; color: #9A9FBE; border-color: #E3E6F2; }
QPushButton[role="small"] { padding: 6px 12px; font-size: 13px; border-radius: 9px; }
QPushButton[role="small"]:focus { padding: 5px 11px; }
QPushButton[role="primary"] {
    background-color: #F5C518;
    color: #171A33;
    border: 1px solid #E3B10E;
}
QPushButton[role="primary"]:hover { background-color: #FFD23F; border-color: #D9A600; }
QPushButton[role="primary"]:pressed { background-color: #E1AE06; border-color: #C99A05; }
QPushButton[role="primary"]:focus { border: 2px solid #171A33; padding: 8px 15px; }
QPushButton[role="primary"]:disabled {
    background-color: #EFE3BC;
    color: #9A9FBE;
    border-color: #EFE3BC;
}
QPushButton[role="ghost"] {
    background-color: transparent;
    border: 1px solid transparent;
    color: #171A33;
    padding: 7px 10px;
}
QPushButton[role="ghost"]:hover { background-color: #EDEFFD; }
QPushButton[role="ghost"]:pressed { background-color: #DDE0FB; }
QPushButton[role="ghost"]:focus { border: 2px solid #4A44D6; padding: 6px 9px; }
QPushButton[role="ghost"]:disabled { background-color: transparent; color: #9A9FBE; }

/* Inputs */
QLineEdit {
    background-color: #FFFFFF;
    border: 1px solid #CBD0E6;
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 14px;
    selection-background-color: #D9DCFB;
    selection-color: #171A33;
}
QLineEdit:focus { border: 2px solid #4A44D6; padding: 8px 11px; }
QLineEdit#pathField { background-color: #F8F9FD; color: #2B2F52; border: 1px solid #E3E6F2; }
QLineEdit#pathField:focus { border: 1px solid #E3E6F2; padding: 9px 12px; }

QComboBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD0E6;
    border-radius: 10px;
    padding: 8px 12px;
    padding-right: 34px;
    font-size: 14px;
    font-weight: 600;
    color: #171A33;
    combobox-popup: 0;
}
QComboBox:hover { border-color: #AEB4D4; }
QComboBox:focus { border: 2px solid #4A44D6; padding: 7px 11px; padding-right: 33px; }
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 32px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow { image: url(__ASSETS__/chevron.png); width: 14px; height: 14px; }
QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    border: 1px solid #CBD0E6;
    padding: 4px;
    outline: 0;
    selection-background-color: #EDEFFD;
    selection-color: #171A33;
}
QComboBox QAbstractItemView::item {
    padding: 6px 9px;
    border: none;
    border-radius: 6px;
}
QComboBox QAbstractItemView::item:hover, QComboBox QAbstractItemView::item:selected {
    background-color: #EDEFFD;
    color: #171A33;
}

/* Tables */
QTableWidget {
    background-color: #FFFFFF;
    alternate-background-color: #F8F9FD;
    border: none;
    gridline-color: transparent;
    outline: 0;
    selection-background-color: #EDEFFD;
    selection-color: #171A33;
    font-size: 13px;
}
QTableWidget::item { padding: 0 10px; border: none; }
QHeaderView { background-color: transparent; }
QHeaderView::section {
    background-color: #EEF0F8;
    color: #5F6485;
    border: none;
    border-bottom: 1px solid #E3E6F2;
    padding: 8px 10px;
    font-size: 12px;
    font-weight: 700;
}
QTableCornerButton::section { background-color: #EEF0F8; border: none; }
QAbstractScrollArea::corner { background-color: #FFFFFF; }

/* Progress and scrollbars */
QProgressBar {
    background-color: #E3E6F2;
    border: none;
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk { background-color: #F5C518; border-radius: 3px; }
QProgressBar#micLevel { min-height: 10px; max-height: 10px; border-radius: 5px; }
QProgressBar#micLevel::chunk { border-radius: 5px; }
QScrollBar:vertical { background: transparent; width: 11px; margin: 2px 1px 2px 1px; }
QScrollBar::handle:vertical { background: #CBD0E6; min-height: 30px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: #AEB4D4; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; background: transparent; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 1px 2px 1px 2px; }
QScrollBar::handle:horizontal { background: #CBD0E6; min-width: 30px; border-radius: 4px; }
QScrollBar::handle:horizontal:hover { background: #AEB4D4; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; background: transparent; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QSplitter::handle { background: transparent; }
QListWidget#folderList { background: transparent; border: none; outline: 0; padding: 0; selection-color: #171A33; }
QListWidget#folderList::item { border-radius: 8px; margin: 1px 0; padding: 8px 10px; border: 1px solid transparent; }
QListWidget#folderList::item:hover { background-color: #F3F4FE; }
QListWidget#folderList::item:selected { background-color: #E8EAFD; border: 1px solid #C5C9F4; color: #171A33; }

/* Notes */
QFrame#formatBar { background-color: #F8F9FD; border: 1px solid #E3E6F2; border-radius: 11px; }
QFrame#formatBar QComboBox { padding: 5px 10px; padding-right: 30px; font-size: 12px; }
QFrame#formatBar QComboBox:focus { padding: 4px 9px; padding-right: 29px; }
QPushButton[role="format"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 8px;
    font-size: 12px;
    font-weight: 600;
    color: #2B2F52;
}
QPushButton[role="format"]:hover { background-color: #EDEFFD; border-color: #C5C9F4; }
QPushButton[role="format"]:pressed { background-color: #DDE0FB; }
QPushButton[role="format"]:checked { background-color: #DDE0FB; border-color: #C5C9F4; color: #171A33; }
QPushButton[role="format"]:focus { border: 2px solid #4A44D6; padding: 4px 7px; }
QPushButton[role="format"]:disabled { background-color: transparent; border-color: transparent; color: #9A9FBE; }
QPushButton[role="format"][fmt="bold"] { font-weight: 800; }
QPushButton[role="format"][fmt="italic"] { font-style: italic; }
QLineEdit#noteTitle {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 4px 8px;
    font-size: 22px;
    font-weight: 700;
    color: #171A33;
}
QLineEdit#noteTitle:hover { border-color: #E3E6F2; }
QLineEdit#noteTitle:focus { background-color: #FBFCFF; border: 1px solid #C5C9F4; padding: 4px 8px; }
QLineEdit#noteSearch { background-color: #F8F9FD; padding: 7px 11px; font-size: 13px; border-radius: 9px; }
QLineEdit#noteSearch:focus { border: 2px solid #4A44D6; padding: 6px 10px; }
QLineEdit#tableSearch { background-color: #F8F9FD; padding: 7px 11px; font-size: 13px; border-radius: 9px; }
QLineEdit#tableSearch:focus { border: 2px solid #4A44D6; padding: 6px 10px; }
QLineEdit#jexterInput { padding: 11px 13px; font-size: 15px; }
QLineEdit#jexterInput:focus { padding: 10px 12px; }
QTextEdit#jexterLog {
    background-color: #FBFCFF;
    border: 1px solid #E3E6F2;
    border-radius: 12px;
    padding: 12px;
    font-size: 14px;
}
QTextEdit#noteBody {
    background-color: #FFFFFF;
    border: none;
    padding: 2px;
    selection-background-color: #D9DCFB;
    selection-color: #171A33;
}
QListWidget#notesList { background: transparent; border: none; outline: 0; padding: 0; }
QListWidget#notesList::item { border-radius: 10px; margin: 2px 0; padding: 0; border: 1px solid transparent; }
QListWidget#notesList::item:hover { background-color: #F3F4FE; }
QListWidget#notesList::item:selected { background-color: #E8EAFD; border: 1px solid #C5C9F4; }
QWidget#noteRow { background: transparent; }
QLabel#noteRowTitle { font-size: 14px; font-weight: 700; color: #171A33; background: transparent; }
QLabel#noteRowSnippet { font-size: 12px; color: #5F6485; background: transparent; }
QLabel#noteRowDate { font-size: 11px; color: #9A9FBE; background: transparent; }

QMessageBox { background-color: #FFFFFF; }
QMessageBox QLabel { font-size: 14px; color: #171A33; }
QMessageBox QPushButton { min-width: 84px; }
"""


def asset_path(name: str) -> Path:
    return ASSETS_DIR / name


def app_icon() -> QIcon:
    return QIcon(str(asset_path("app.ico")))


def asset_pixmap(name: str) -> QPixmap:
    return QPixmap(str(asset_path(name)))


def build_stylesheet() -> str:
    return _STYLESHEET.replace("__FONT__", _FONT_FAMILY).replace("__ASSETS__", ASSETS_DIR.as_posix())


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#F4F6FC"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#F8F9FD"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#171A33"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#171A33"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#171A33"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#F5C518"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#171A33"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#171A33"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#FFFFFF"))
    app.setPalette(palette)
    app.setStyleSheet(build_stylesheet())
