"""Application palette, stylesheet, and bundled asset lookup."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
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
QMainWindow, QWidget#appRoot, QDialog { background-color: #FFFFFF; }
QScrollArea#homeScroll, QScrollArea#jexterSetupScroll, QScrollArea#monitorScroll, QScrollArea#navScroll {
    background: transparent; border: none;
}
QScrollArea#homeScroll > QWidget > QWidget,
QScrollArea#jexterSetupScroll > QWidget > QWidget,
QScrollArea#monitorScroll > QWidget > QWidget,
QScrollArea#navScroll > QWidget > QWidget { background: transparent; }
QFrame#topBar { background-color: #FFFFFF; border: none; border-bottom: 1px solid #E6E8F0; }
QLabel { background: transparent; }
QToolTip { background-color: #171A33; color: #FFFFFF; border: none; padding: 6px 8px; font-size: 12px; }

/* Sidebar */
QFrame#sidebar { background-color: #F4F5F9; border: none; border-right: 1px solid #E6E8F0; }
QLabel[role="wordmark"] { font-size: 17px; font-weight: 700; padding: 2px 10px 8px 10px; }
QLabel[role="navGroup"] { font-size: 12px; font-weight: 700; color: #5C6184; padding: 12px 10px 3px 10px; }
QLabel[role="navFoot"] { font-size: 12px; color: #5C6184; padding: 4px 10px 0 10px; }
QPushButton[role="nav"] {
    background-color: transparent;
    border: 2px solid transparent;
    border-radius: 8px;
    padding: 4px 8px;
    text-align: left;
    font-size: 13px;
    font-weight: 600;
    color: #2B2F52;
}
QPushButton[role="nav"]:hover { background-color: #E9EAF2; }
QPushButton[role="nav"]:checked { background-color: #E3E2FA; color: #171A33; }
QPushButton[role="nav"]:focus { border-color: #4A44D6; }

/* Typography */
QLabel[role="heroTitle"] { font-size: 28px; font-weight: 700; }
QLabel[role="heroSubtitle"] { font-size: 15px; color: #4B5070; }
QLabel[role="pageTitle"] { font-size: 21px; font-weight: 700; }
QLabel[role="pageSummary"] { font-size: 13px; color: #5C6184; }
QLabel[role="cardTitle"] { font-size: 21px; font-weight: 700; }
QLabel[role="cardBody"] { font-size: 14px; color: #4B5070; }
QLabel[role="sectionTitle"] { font-size: 14px; font-weight: 700; }
QLabel[role="sectionLabel"] { font-size: 12px; font-weight: 700; color: #5C6184; }
QLabel[role="panelTitle"] { font-size: 16px; font-weight: 700; }
QLabel[role="fieldLabel"] { font-size: 12px; font-weight: 700; color: #4B5070; }
QLabel[role="muted"] { font-size: 13px; color: #5C6184; }
QLabel[role="hint"] { font-size: 12px; color: #5C6184; }
QLabel[role="summary"] { font-size: 15px; font-weight: 700; }
QLabel[role="emptyTitle"] { font-size: 18px; font-weight: 700; }
QLabel[role="emptyBody"] { font-size: 14px; color: #5C6184; }
QLabel[role="placeholderTitle"] { font-size: 17px; font-weight: 700; color: #2B2F52; }
QLabel[role="rowTitle"] { font-size: 15px; font-weight: 700; }
QLabel[role="rowBody"] { font-size: 13px; color: #5C6184; }
QLabel#iconTile { background-color: #F1F2F8; border-radius: 10px; }
QLabel#plusBadge {
    background-color: #ECEBFD;
    border-radius: 28px;
    font-size: 26px;
    font-weight: 600;
}
QLabel[role="error"] {
    font-size: 13px; color: #B42318; background-color: #FEF0EE;
    border: none; border-radius: 8px; padding: 9px 12px;
}
QLabel[role="success"] {
    font-size: 13px; color: #14703F; background-color: #E8F6EE;
    border: none; border-radius: 8px; padding: 9px 12px;
}
QFrame#updatePrompt { background-color: #ECEBFD; border: none; border-radius: 10px; }
QLabel[role="updateText"] { font-size: 13px; color: #3F4366; }
QFrame#updatePrompt QProgressBar { background-color: #FFFFFF; }
QFrame#updatePrompt QPushButton[role="ghost"]:hover { background-color: #DEDCFA; }
QLabel#protoPill {
    background-color: #ECEBFD; color: #2F2A9E; border-radius: 9px;
    padding: 2px 8px; font-size: 11px; font-weight: 700;
}
QFrame#protoNote { background-color: #F3F3FD; border: none; border-radius: 8px; }
QFrame#protoNote QLabel { font-size: 13px; }
QLabel#countPill {
    background-color: #F1F2F8; color: #4B5070; border-radius: 9px;
    padding: 3px 10px; font-size: 12px; font-weight: 600;
}
QLabel#tagPill {
    background-color: #F1F2F8; color: #4B5070; border-radius: 9px;
    padding: 4px 10px; font-size: 12px; font-weight: 600;
}

/* Surfaces: flat, separated by a hairline or a tone, never a shadow */
QFrame#card { background-color: #FFFFFF; border: 1px solid #E6E8F0; border-radius: 10px; }
QFrame#listRow { background-color: transparent; border: 2px solid transparent; border-radius: 10px; }
QFrame#listRow:hover { background-color: #F4F5F9; }
QFrame#listRow:focus { border-color: #4A44D6; }
QFrame#emptyCard { background-color: #F7F8FB; border: none; border-radius: 10px; }
QFrame#tableFrame { background-color: #FFFFFF; border: 1px solid #E6E8F0; border-radius: 8px; }
QFrame#topDivider { background-color: #E6E8F0; border: none; min-height: 1px; max-height: 1px; }
QFrame#vDivider { background-color: #E6E8F0; border: none; min-width: 1px; max-width: 1px; }

/* Buttons: one shape; the fill says how much the action matters */
QPushButton {
    background-color: #EEF0F6;
    color: #171A33;
    border: 2px solid transparent;
    border-radius: 8px;
    padding: 7px 14px;
    font-size: 14px;
    font-weight: 600;
}
QPushButton:hover { background-color: #E4E6F0; }
QPushButton:pressed { background-color: #D8DBEA; }
QPushButton:focus { border-color: #4A44D6; }
QPushButton:disabled { background-color: #F4F5F9; color: #8A8FAE; }
QPushButton[role="small"] { padding: 4px 11px; font-size: 13px; }
QPushButton[role="primary"] { background-color: #F5C518; }
QPushButton[role="primary"]:hover { background-color: #FFD23F; }
QPushButton[role="primary"]:pressed { background-color: #E1AE06; }
QPushButton[role="primary"]:focus { border-color: #171A33; }
QPushButton[role="primary"]:disabled { background-color: #F6EBBE; color: #8A8468; }
QPushButton[role="danger"] { background-color: #FEF0EE; color: #B42318; }
QPushButton[role="danger"]:hover { background-color: #FBDFDB; }
QPushButton[role="danger"]:pressed { background-color: #F7CBC6; }
QPushButton[role="danger"]:disabled { background-color: #F4F5F9; color: #8A8FAE; }
QPushButton[role="dangerSolid"] { background-color: #B42318; color: #FFFFFF; }
QPushButton[role="dangerSolid"]:hover { background-color: #961D14; }
QPushButton[role="dangerSolid"]:focus { border-color: #171A33; }
QPushButton[role="dangerSolid"]:disabled { background-color: #F4F5F9; color: #8A8FAE; }
QPushButton[role="ghost"] { background-color: transparent; padding: 6px 9px; }
QPushButton[role="ghost"]:hover { background-color: #EEF0F6; }
QPushButton[role="ghost"]:pressed { background-color: #D8DBEA; }
QPushButton[role="ghost"]:disabled { background-color: transparent; color: #8A8FAE; }

/* Checkboxes: the border must stay visible on white (3:1 or better) */
QCheckBox::indicator, QTableView::indicator {
    width: 16px; height: 16px; background: #FFFFFF; border: 1px solid #6B7093; border-radius: 4px;
}
QCheckBox::indicator:hover { border-color: #4A44D6; }
QCheckBox::indicator:checked, QTableView::indicator:checked {
    background: #4A44D6; border-color: #4A44D6; image: url(__ASSETS__/check.png);
}
QCheckBox::indicator:disabled { background: #EEF0F6; border-color: #C7CBDC; }
QCheckBox::indicator:focus { width: 14px; height: 14px; border: 2px solid #171A33; }

/* Inputs */
QLineEdit {
    background-color: #FFFFFF;
    border: 1px solid #C7CBDC;
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 14px;
    selection-background-color: #D9DCFB;
    selection-color: #171A33;
}
QLineEdit:focus { border: 2px solid #4A44D6; padding: 7px 11px; }
QLineEdit:disabled { background-color: #F4F5F9; color: #6B7093; border-color: #E6E8F0; }
QLineEdit#pathField { background-color: #F7F8FB; color: #2B2F52; border: 1px solid #F7F8FB; }
QLineEdit#pathField:focus { border: 1px solid #4A44D6; padding: 8px 12px; }

QComboBox {
    background-color: #FFFFFF;
    border: 1px solid #C7CBDC;
    border-radius: 8px;
    padding: 7px 12px;
    padding-right: 34px;
    font-size: 14px;
    font-weight: 600;
    combobox-popup: 0;
}
QComboBox:hover { border-color: #9EA3C0; }
QComboBox:focus { border: 2px solid #4A44D6; padding: 6px 11px; padding-right: 33px; }
QComboBox:disabled { background-color: #F4F5F9; color: #6B7093; border-color: #E6E8F0; }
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
    border: 1px solid #C7CBDC;
    padding: 4px;
    outline: 0;
    selection-background-color: #ECEBFD;
    selection-color: #171A33;
}
QComboBox QAbstractItemView::item { padding: 6px 9px; border: none; border-radius: 6px; }
QComboBox QAbstractItemView::item:hover, QComboBox QAbstractItemView::item:selected {
    background-color: #ECEBFD;
    color: #171A33;
}

/* Tabs */
QTabWidget::pane { border: none; border-top: 1px solid #E6E8F0; }
QTabBar::tab {
    background: transparent; border: none; border-bottom: 2px solid transparent;
    padding: 8px 14px; font-weight: 600; color: #5C6184;
}
QTabBar::tab:hover { color: #171A33; }
QTabBar::tab:selected { color: #171A33; border-bottom-color: #4A44D6; }
QTabBar::tab:focus { background: #ECEBFD; }

/* Tables */
QTableWidget {
    background-color: #FFFFFF;
    alternate-background-color: #FAFAFD;
    border: 2px solid transparent;
    gridline-color: transparent;
    outline: 0;
    selection-background-color: #ECEBFD;
    selection-color: #171A33;
    font-size: 13px;
}
QTableWidget::item { padding: 0 10px; border: none; }
QListWidget { background-color: #FFFFFF; border: 2px solid transparent; outline: 0; }
QListWidget::item { padding: 6px 9px; border-radius: 6px; }
QListWidget::item:selected { background-color: #ECEBFD; color: #171A33; }
QTableWidget:focus, QListWidget:focus { border: 2px solid #4A44D6; }
QHeaderView { background-color: transparent; }
QHeaderView::section {
    background-color: #F4F5F9;
    color: #5C6184;
    border: none;
    border-bottom: 1px solid #E6E8F0;
    padding: 8px 10px;
    font-size: 12px;
    font-weight: 700;
}
QTableCornerButton::section { background-color: #F4F5F9; border: none; }
QAbstractScrollArea::corner { background-color: #FFFFFF; }

/* Progress and scrollbars */
QProgressBar {
    background-color: #E6E8F0; border: none; border-radius: 3px;
    min-height: 6px; max-height: 6px; text-align: center; color: transparent;
}
QProgressBar::chunk { background-color: #F5C518; border-radius: 3px; }
QProgressBar#micLevel { min-height: 10px; max-height: 10px; border-radius: 5px; }
QProgressBar#micLevel::chunk { border-radius: 5px; }
QScrollBar:vertical { background: transparent; width: 11px; margin: 2px 1px 2px 1px; }
QScrollBar::handle:vertical { background: #CDD0E0; min-height: 30px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: #A9AEC9; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; background: transparent; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 1px 2px 1px 2px; }
QScrollBar::handle:horizontal { background: #CDD0E0; min-width: 30px; border-radius: 4px; }
QScrollBar::handle:horizontal:hover { background: #A9AEC9; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; background: transparent; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QSplitter::handle { background: transparent; }
QListWidget#folderList { background: transparent; border: 2px solid transparent; outline: 0; padding: 0; selection-color: #171A33; }
QListWidget#folderList:focus, QListWidget#notesList:focus { border: 2px solid #4A44D6; border-radius: 10px; }
QListWidget#folderList::item { border-radius: 8px; margin: 1px 0; padding: 8px 10px; border: none; }
QListWidget#folderList::item:hover { background-color: #F4F5F9; }
QListWidget#folderList::item:selected { background-color: #ECEBFD; color: #171A33; }

/* Notes */
QFrame#formatBar { background-color: #F7F8FB; border: none; border-radius: 8px; }
QFrame#formatBar QComboBox { padding: 4px 10px; padding-right: 30px; font-size: 12px; }
QFrame#formatBar QComboBox:focus { padding: 3px 9px; padding-right: 29px; }
QPushButton[role="format"] {
    background-color: transparent; padding: 4px 7px; font-size: 12px; color: #2B2F52;
}
QPushButton[role="format"]:hover { background-color: #E9EAF2; }
QPushButton[role="format"]:pressed { background-color: #D8DBEA; }
QPushButton[role="format"]:checked { background-color: #E3E2FA; color: #171A33; }
QPushButton[role="format"]:disabled { background-color: transparent; color: #8A8FAE; }
QPushButton[role="format"][fmt="bold"] { font-weight: 800; }
QPushButton[role="format"][fmt="italic"] { font-style: italic; }
QLineEdit#noteTitle {
    background-color: transparent; border: 1px solid transparent; border-radius: 8px;
    padding: 4px 8px; font-size: 22px; font-weight: 700;
}
QLineEdit#noteTitle:hover { border-color: #E6E8F0; }
QLineEdit#noteTitle:focus { border: 1px solid #4A44D6; padding: 4px 8px; }
QLineEdit#noteSearch, QLineEdit#tableSearch { padding: 7px 11px; font-size: 13px; }
QLineEdit#noteSearch:focus, QLineEdit#tableSearch:focus { padding: 6px 10px; }
QLineEdit#homeSearch { padding: 11px 14px; font-size: 15px; }
QLineEdit#homeSearch:focus { padding: 10px 13px; }
QLineEdit#jexterInput { padding: 10px 13px; font-size: 15px; }
QLineEdit#jexterInput:focus { padding: 9px 12px; }
QTextEdit#jexterLog {
    background-color: #F7F8FB; border: none; border-radius: 8px; padding: 12px; font-size: 14px;
}
QTextEdit#jexterLog:focus { border: 2px solid #4A44D6; padding: 10px; }
QTextEdit#noteBody {
    background-color: #FFFFFF; border: none; padding: 2px;
    selection-background-color: #D9DCFB; selection-color: #171A33;
}
QListWidget#notesList { background: transparent; border: 2px solid transparent; outline: 0; padding: 0; }
QListWidget#notesList::item { border-radius: 8px; margin: 2px 0; padding: 0; border: none; }
QListWidget#notesList::item:hover { background-color: #F4F5F9; }
QListWidget#notesList::item:selected { background-color: #ECEBFD; }
QWidget#noteRow { background: transparent; }
QLabel#noteRowTitle { font-size: 14px; font-weight: 700; background: transparent; }
QLabel#noteRowSnippet { font-size: 12px; color: #4B5070; background: transparent; }
QLabel#noteRowDate { font-size: 11px; color: #5C6184; background: transparent; }

QMessageBox { background-color: #FFFFFF; }
QMessageBox QLabel { font-size: 14px; }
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
    # The stylesheet is light only; without this, Windows dark mode leaks into unstyled parts.
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#FAFAFD"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#171A33"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#171A33"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#171A33"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#ECEBFD"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#171A33"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#171A33"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#5C6184"))
    app.setPalette(palette)
    app.setStyleSheet(build_stylesheet())
