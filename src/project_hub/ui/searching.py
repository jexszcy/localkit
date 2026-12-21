"""Search-result table delegate: draws matched words with a highlight inside cells."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QRect, Qt
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QPainter, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from ..core.search import match_spans

_HIGHLIGHT = QColor("#FFE58A")
_INK = QColor("#1E1B12")


class HighlightDelegate(QStyledItemDelegate):
    """Highlights the parts of each cell's text that match the current search words."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.query = ""

    def set_query(self, query: str) -> None:
        word = query.strip()
        if word == self.query:
            return
        self.query = word
        view = self.parent()
        if isinstance(view, QAbstractItemView):
            view.viewport().update()

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        spans = match_spans(text, self.query) if self.query and text else []
        if not spans:
            super().paint(painter, option, index)
            return

        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        widget = opt.widget
        style = widget.style() if widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)
        rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, widget)
        if not rect.isValid() or rect.width() <= 0:
            return

        metrics = QFontMetrics(opt.font)
        shown = metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, rect.width())
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        if isinstance(brush, QBrush) and brush.style() != Qt.BrushStyle.NoBrush:
            pen_color = brush.color()
        elif opt.state & QStyle.StateFlag.State_Selected:
            pen_color = opt.palette.color(QPalette.ColorRole.HighlightedText)
        else:
            pen_color = opt.palette.color(QPalette.ColorRole.Text)

        painter.save()
        painter.setClipRect(rect)
        painter.setFont(opt.font)
        total = metrics.horizontalAdvance(shown)
        if opt.displayAlignment & Qt.AlignmentFlag.AlignRight:
            x = rect.right() - total
        elif opt.displayAlignment & Qt.AlignmentFlag.AlignHCenter:
            x = rect.left() + (rect.width() - total) // 2
        else:
            x = rect.left()
        baseline = rect.top() + (rect.height() - metrics.height()) // 2 + metrics.ascent()
        position = 0
        for start, end in match_spans(shown, self.query):
            if start > position:
                segment = shown[position:start]
                painter.setPen(pen_color)
                painter.drawText(x, baseline, segment)
                x += metrics.horizontalAdvance(segment)
            matched = shown[start:end]
            width = metrics.horizontalAdvance(matched)
            painter.fillRect(QRect(x - 1, baseline - metrics.ascent(), width + 2, metrics.height()), _HIGHLIGHT)
            painter.setPen(_INK)
            painter.drawText(x, baseline, matched)
            x += width
            position = end
        if position < len(shown):
            painter.setPen(pen_color)
            painter.drawText(x, baseline, shown[position:])
        painter.restore()
