"""Application palette, stylesheet, and bundled asset lookup."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QIcon, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
_FONT_FAMILY = '"Segoe UI"'

_STYLESHEET = """
QWidget {
    color: #1E1B12;
    font-family: __FONT__;
    font-size: 14px;
}
QMainWindow, QWidget#appRoot { background-color: #FAF6EA; }
QScrollArea#homeScroll, QScrollArea#jexterSetupScroll, QScrollArea#monitorScroll { background: transparent; border: none; }
QScrollArea#homeScroll > QWidget > QWidget,
QScrollArea#jexterSetupScroll > QWidget > QWidget,
QScrollArea#monitorScroll > QWidget > QWidget { background: transparent; }
QFrame#topBar { background-color: #FFFFFF; border-bottom: 1px solid #ECE3CC; }
QLabel { background: transparent; }
QToolTip { background-color: #1E1B12; color: #FFFFFF; border: none; padding: 6px 8px; font-size: 12px; }

/* Typography */
QLabel[role="wordmark"] { font-size: 18px; font-weight: 700; color: #1A1710; }
QLabel[role="eyebrow"] { font-size: 11px; font-weight: 700; color: #8A5A00; }
QLabel[role="heroTitle"] { font-size: 40px; font-weight: 700; color: #1A1710; }
QLabel[role="heroSubtitle"] { font-size: 16px; color: #6B6350; }
QLabel[role="pageTitle"] { font-size: 19px; font-weight: 700; color: #1A1710; }
QLabel[role="cardTitle"] { font-size: 23px; font-weight: 700; color: #1A1710; }
QLabel[role="cardBody"] { font-size: 15px; color: #5C5544; }
QLabel[role="sectionLabel"] { font-size: 12px; font-weight: 700; color: #7A715C; }
QLabel[role="panelTitle"] { font-size: 17px; font-weight: 700; color: #1A1710; }
QLabel[role="fieldLabel"] { font-size: 12px; font-weight: 700; color: #665F4E; }
QLabel[role="muted"] { font-size: 13px; color: #857E6D; }
QLabel[role="credit"] { font-size: 11px; color: #ADA48D; }
QLabel[role="hint"] { font-size: 12px; color: #857E6D; }
QLabel[role="summary"] { font-size: 15px; font-weight: 700; color: #1A1710; }
QLabel[role="emptyTitle"] { font-size: 20px; font-weight: 700; color: #1A1710; }
QLabel[role="emptyBody"] { font-size: 14px; color: #7A715C; }
QLabel[role="placeholderTitle"] { font-size: 18px; font-weight: 700; color: #3B3527; }
QLabel#iconTile { background-color: #FFF1C2; border-radius: 18px; }
QLabel#plusBadge {
    background-color: #FFF1C2;
    color: #8A5A00;
    border-radius: 28px;
    font-size: 26px;
    font-weight: 600;
}
QLabel[role="error"] {
    font-size: 13px;
    color: #8E2A1F;
    background-color: #FDECEA;
    border: 1px solid #F3C6BF;
    border-radius: 9px;
    padding: 9px 12px;
}
QLabel[role="success"] {
    font-size: 13px;
    color: #1E6B3A;
    background-color: #E7F5EA;
    border: 1px solid #C2E3CC;
    border-radius: 9px;
    padding: 9px 12px;
}
QLabel#pillLocal {
    background-color: #1E1B12;
    color: #FFD43B;
    border: 1px solid #1E1B12;
    border-radius: 13px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#protoPill {
    background-color: #FFF1C2;
    color: #6B4A00;
    border: 1px solid #EED58C;
    border-radius: 11px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}
QFrame#protoNote {
    background-color: #FFF8E3;
    border: 1px solid #EED58C;
    border-radius: 9px;
}
QFrame#protoNote QLabel { color: #6B4300; font-size: 13px; }
QLabel#countPill {
    background-color: #F5EEDB;
    color: #5C5544;
    border-radius: 11px;
    padding: 3px 10px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#tagPill {
    background-color: #FAF6EC;
    color: #5C5544;
    border: 1px solid #EBE3CE;
    border-radius: 11px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}

/* Surfaces */
QFrame#card { background-color: #FFFFFF; border: 1px solid #ECE3CC; border-radius: 16px; }
QFrame#listRow { background-color: #FFFFFF; border: 1px solid #ECE3CC; border-radius: 14px; }
QFrame#listRow:hover { background-color: #FFFBEF; border-color: #E7C95C; }
QLabel[role="rowTitle"] { font-size: 19px; font-weight: 700; color: #1A1710; }
QLabel[role="rowNumber"] { font-size: 12px; font-weight: 700; color: #8A5A00; }
QLabel[role="rowBody"] { font-size: 14px; color: #5C5544; }
QFrame#emptyCard { background-color: #FCF9F0; border: 1px dashed #DCD2B8; border-radius: 16px; }
QFrame#tableFrame { background-color: #FFFFFF; border: 1px solid #EDE5CE; border-radius: 10px; }
QFrame#topDivider { background-color: #ECE3CC; border: none; min-height: 1px; max-height: 1px; }
QFrame#vDivider { background-color: #ECE3CC; border: none; min-width: 1px; max-width: 1px; }

/* Buttons */
QPushButton {
    background-color: #FFFFFF;
    color: #1E1B12;
    border: 1px solid #D8CDB2;
    border-radius: 10px;
    padding: 9px 16px;
    font-size: 14px;
    font-weight: 600;
}
QPushButton:hover { background-color: #FFF8E3; border-color: #C4B693; }
QPushButton:pressed { background-color: #FBEFC8; }
QPushButton:focus { border: 2px solid #8A5A00; padding: 8px 15px; }
QPushButton:disabled { background-color: #F5F0E4; color: #A39A82; border-color: #EAE2CE; }
QPushButton[role="small"] { padding: 6px 12px; font-size: 13px; border-radius: 9px; }
QPushButton[role="small"]:focus { padding: 5px 11px; }
QPushButton[role="primary"] {
    background-color: #F5C518;
    color: #1E1B12;
    border: 1px solid #E3B10E;
}
QPushButton[role="primary"]:hover { background-color: #FFD23F; border-color: #D9A600; }
QPushButton[role="primary"]:pressed { background-color: #E1AE06; border-color: #C99A05; }
QPushButton[role="primary"]:focus { border: 2px solid #1E1B12; padding: 8px 15px; }
QPushButton[role="primary"]:disabled {
    background-color: #EFE3BC;
    color: #A39A82;
    border-color: #EFE3BC;
}
QPushButton[role="ghost"] {
    background-color: transparent;
    border: 1px solid transparent;
    color: #8A5A00;
    padding: 7px 10px;
}
QPushButton[role="ghost"]:hover { background-color: #FFF4D1; }
QPushButton[role="ghost"]:pressed { background-color: #FBE9AE; }
QPushButton[role="ghost"]:focus { border: 2px solid #8A5A00; padding: 6px 9px; }
QPushButton[role="ghost"]:disabled { background-color: transparent; color: #A39A82; }

/* Inputs */
QLineEdit {
    background-color: #FFFFFF;
    border: 1px solid #D8CDB2;
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 14px;
    selection-background-color: #FCE9A8;
    selection-color: #1E1B12;
}
QLineEdit:focus { border: 2px solid #8A5A00; padding: 8px 11px; }
QLineEdit#pathField { background-color: #FCF9F0; color: #3B3527; border: 1px solid #E9E0C8; }
QLineEdit#pathField:focus { border: 1px solid #E9E0C8; padding: 9px 12px; }

QComboBox {
    background-color: #FFFFFF;
    border: 1px solid #D8CDB2;
    border-radius: 10px;
    padding: 8px 12px;
    padding-right: 34px;
    font-size: 14px;
    font-weight: 600;
    color: #1E1B12;
    combobox-popup: 0;
}
QComboBox:hover { border-color: #C4B693; }
QComboBox:focus { border: 2px solid #8A5A00; padding: 7px 11px; padding-right: 33px; }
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
    border: 1px solid #D8CDB2;
    padding: 4px;
    outline: 0;
    selection-background-color: #FFF4D1;
    selection-color: #1E1B12;
}
QComboBox QAbstractItemView::item {
    padding: 6px 9px;
    border: none;
    border-radius: 6px;
}
QComboBox QAbstractItemView::item:hover, QComboBox QAbstractItemView::item:selected {
    background-color: #FFF4D1;
    color: #1E1B12;
}

/* Tables */
QTableWidget {
    background-color: #FFFFFF;
    alternate-background-color: #FCF9F0;
    border: none;
    gridline-color: transparent;
    outline: 0;
    selection-background-color: #FFF4D1;
    selection-color: #1E1B12;
    font-size: 13px;
}
QTableWidget::item { padding: 0 10px; border: none; }
QHeaderView { background-color: transparent; }
QHeaderView::section {
    background-color: #F7F2E4;
    color: #746B55;
    border: none;
    border-bottom: 1px solid #EBE3CE;
    padding: 8px 10px;
    font-size: 12px;
    font-weight: 700;
}
QTableCornerButton::section { background-color: #F7F2E4; border: none; }
QAbstractScrollArea::corner { background-color: #FFFFFF; }

/* Progress and scrollbars */
QProgressBar {
    background-color: #EDE5CE;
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
QScrollBar::handle:vertical { background: #DCD2B8; min-height: 30px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: #C4B693; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; background: transparent; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 1px 2px 1px 2px; }
QScrollBar::handle:horizontal { background: #DCD2B8; min-width: 30px; border-radius: 4px; }
QScrollBar::handle:horizontal:hover { background: #C4B693; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; background: transparent; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QSplitter::handle { background: transparent; }
QListWidget#folderList { background: transparent; border: none; outline: 0; padding: 0; selection-color: #8A5A00; }
QListWidget#folderList::item { border-radius: 8px; margin: 1px 0; padding: 8px 10px; border: 1px solid transparent; }
QListWidget#folderList::item:hover { background-color: #FFF8E3; }
QListWidget#folderList::item:selected { background-color: #FFF1C2; border: 1px solid #EED58C; color: #8A5A00; }

/* Notes */
QFrame#formatBar { background-color: #FCF9F0; border: 1px solid #EDE5CE; border-radius: 11px; }
QFrame#formatBar QComboBox { padding: 5px 10px; padding-right: 30px; font-size: 12px; }
QFrame#formatBar QComboBox:focus { padding: 4px 9px; padding-right: 29px; }
QPushButton[role="format"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 8px;
    font-size: 12px;
    font-weight: 600;
    color: #3B3527;
}
QPushButton[role="format"]:hover { background-color: #FFF4D1; border-color: #EED58C; }
QPushButton[role="format"]:pressed { background-color: #FBE9AE; }
QPushButton[role="format"]:checked { background-color: #FBEBB4; border-color: #E3CD8A; color: #745000; }
QPushButton[role="format"]:focus { border: 2px solid #8A5A00; padding: 4px 7px; }
QPushButton[role="format"]:disabled { background-color: transparent; border-color: transparent; color: #A39A82; }
QPushButton[role="format"][fmt="bold"] { font-weight: 800; }
QPushButton[role="format"][fmt="italic"] { font-style: italic; }
QLineEdit#noteTitle {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 4px 8px;
    font-size: 22px;
    font-weight: 700;
    color: #1A1710;
}
QLineEdit#noteTitle:hover { border-color: #EDE5CE; }
QLineEdit#noteTitle:focus { background-color: #FFFDF7; border: 1px solid #E3CD8A; padding: 4px 8px; }
QLineEdit#noteSearch { background-color: #FCF9F0; padding: 7px 11px; font-size: 13px; border-radius: 9px; }
QLineEdit#noteSearch:focus { border: 2px solid #8A5A00; padding: 6px 10px; }
QLineEdit#tableSearch { background-color: #FCF9F0; padding: 7px 11px; font-size: 13px; border-radius: 9px; }
QLineEdit#tableSearch:focus { border: 2px solid #8A5A00; padding: 6px 10px; }
QLineEdit#jexterInput { padding: 11px 13px; font-size: 15px; }
QLineEdit#jexterInput:focus { padding: 10px 12px; }
QTextEdit#jexterLog {
    background-color: #FFFDF6;
    border: 1px solid #EFE6CE;
    border-radius: 12px;
    padding: 12px;
    font-size: 14px;
}
QTextEdit#noteBody {
    background-color: #FFFFFF;
    border: none;
    padding: 2px;
    selection-background-color: #FCE9A8;
    selection-color: #1E1B12;
}
QListWidget#notesList { background: transparent; border: none; outline: 0; padding: 0; }
QListWidget#notesList::item { border-radius: 10px; margin: 2px 0; padding: 0; border: 1px solid transparent; }
QListWidget#notesList::item:hover { background-color: #FFF8E3; }
QListWidget#notesList::item:selected { background-color: #FFF1C2; border: 1px solid #EED58C; }
QWidget#noteRow { background: transparent; }
QLabel#noteRowTitle { font-size: 14px; font-weight: 700; color: #1E1B12; background: transparent; }
QLabel#noteRowSnippet { font-size: 12px; color: #7A715C; background: transparent; }
QLabel#noteRowDate { font-size: 11px; color: #A39A82; background: transparent; }

QMessageBox { background-color: #FFFFFF; }
QMessageBox QLabel { font-size: 14px; color: #1E1B12; }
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
    palette.setColor(QPalette.ColorRole.Window, QColor("#FAF6EA"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#FCF9F0"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#1E1B12"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#1E1B12"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#1E1B12"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#F5C518"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#1E1B12"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#1E1B12"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#FFFFFF"))
    app.setPalette(palette)
    app.setStyleSheet(build_stylesheet())
