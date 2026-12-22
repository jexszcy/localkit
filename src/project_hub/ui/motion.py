"""Shared motion: page slides, staggered entrances, and the animated button.

Everything here is Qt Core/Gui/Widgets only. Motion is skipped when Windows' "Show animations"
is off, when LOCALKIT_NO_ANIMATION is set, and on the offscreen test platform (tests turn it
on explicitly with set_enabled(True) to check the animations themselves).
"""

from __future__ import annotations

import ctypes
import math
import os
import sys
import time

from PySide6.QtCore import QEasingCurve, QObject, QPoint, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QGraphicsEffect,
    QLabel,
    QPushButton,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QWidget,
)

_forced: bool | None = None
_system_animations: bool | None = None


def set_enabled(value: bool | None) -> None:
    """Force motion on/off (tests); None goes back to automatic."""
    global _forced
    _forced = value


def _windows_animations_on() -> bool:
    global _system_animations
    if _system_animations is None:
        _system_animations = True
        if sys.platform == "win32":
            try:
                flag = ctypes.c_int(1)
                if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(flag), 0):  # SPI_GETCLIENTAREAANIMATION
                    _system_animations = bool(flag.value)
            except (OSError, AttributeError):
                pass
    return _system_animations


def enabled() -> bool:
    if _forced is not None:
        return _forced
    if os.environ.get("LOCALKIT_NO_ANIMATION") or QGuiApplication.platformName() == "offscreen":
        return False
    return _windows_animations_on()


def _animate(parent: QObject, start: float, end: float, ms: int, on_value, on_done=None,
             curve: QEasingCurve.Type = QEasingCurve.Type.OutCubic) -> QVariantAnimation:
    anim = QVariantAnimation(parent)
    anim.setStartValue(float(start))
    anim.setEndValue(float(end))
    anim.setDuration(ms)
    anim.setEasingCurve(curve)
    anim.valueChanged.connect(on_value)
    if on_done is not None:
        anim.finished.connect(on_done)
    anim.start()
    return anim


# ------------------------------------------------------------------ slide + fade effect


class _Slide(QGraphicsEffect):
    """Fade and offset a widget while it is drawn; never touches its layout geometry."""

    def __init__(self, dx: int, dy: int, out: bool = False, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._dx, self._dy, self._out = dx, dy, out
        self._p = 0.0

    def set_progress(self, p: float) -> None:
        self._p = p
        self.update()

    def boundingRectFor(self, rect: QRectF) -> QRectF:  # noqa: N802 (Qt override)
        return rect.adjusted(-abs(self._dx), -abs(self._dy), abs(self._dx), abs(self._dy))

    def draw(self, painter: QPainter) -> None:
        pixmap = self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates)  # padded to boundingRectFor()
        if pixmap.isNull():
            return
        offset = self.boundingRect().topLeft().toPoint()
        k = self._p if self._out else 1.0 - self._p
        painter.setOpacity(1.0 - self._p if self._out else self._p)
        painter.drawPixmap(offset + QPoint(round(self._dx * k), round(self._dy * k)), pixmap)


def slide_in(widget: QWidget, dx: int = 0, dy: int = 16, ms: int = 300, delay: int = 0) -> None:
    """Fade the widget in while it glides from (dx, dy) to where it sits."""
    if not enabled():
        return
    effect = _Slide(dx, dy)
    widget.setGraphicsEffect(effect)  # starts invisible, so nothing flashes during the delay

    def run() -> None:
        def done() -> None:
            if widget.graphicsEffect() is effect:
                widget.setGraphicsEffect(None)

        _animate(widget, 0.0, 1.0, ms, effect.set_progress, done)

    if delay:
        QTimer.singleShot(delay, widget, run)
    else:
        run()


def stagger(widgets: list[QWidget], dy: int = 18, step: int = 45, ms: int = 320) -> None:
    for index, widget in enumerate(widgets):
        slide_in(widget, 0, dy, ms, delay=index * step)


# ------------------------------------------------------------------ animated stack


class AnimatedStack(QStackedWidget):
    """A QStackedWidget that slides the old page out and the new page in."""

    DISTANCE = 44

    def __init__(self, parent: QWidget | None = None, *, vertical: bool = False) -> None:
        super().__init__(parent)
        self._vertical = vertical  # for pages with no left-to-right order
        self._overlay: QLabel | None = None
        self._target: QWidget | None = None
        self._anim: QVariantAnimation | None = None

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802 (Qt override)
        self._switch(self.widget(index), lambda: QStackedWidget.setCurrentIndex(self, index))

    def setCurrentWidget(self, widget: QWidget) -> None:  # noqa: N802 (Qt override)
        self._switch(widget, lambda: QStackedWidget.setCurrentWidget(self, widget))

    def _switch(self, target: QWidget | None, apply) -> None:
        old = self.currentWidget()
        self._finish_transition()
        if target is None or old is None or target is old or not enabled() or not self.isVisible():
            apply()
            return
        snapshot = old.grab()
        forward = self.indexOf(target) > self.indexOf(old)
        apply()
        self._play(snapshot, target, forward)

    def _finish_transition(self) -> None:
        if self._anim is not None:
            self._anim.stop()
            self._anim = None
        if self._overlay is not None:
            self._overlay.deleteLater()
            self._overlay = None
        if self._target is not None:
            if isinstance(self._target.graphicsEffect(), _Slide):
                self._target.setGraphicsEffect(None)
            self._target = None

    def _play(self, snapshot, target: QWidget, forward: bool) -> None:
        sign = 1 if forward else -1
        overlay = QLabel(self)
        overlay.setPixmap(snapshot)
        overlay.setGeometry(self.rect())
        overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        leaving = _Slide(0 if self._vertical else -sign * self.DISTANCE, 0, out=True)
        overlay.setGraphicsEffect(leaving)
        overlay.show()
        overlay.raise_()
        arriving = _Slide(0, 14) if self._vertical else _Slide(sign * self.DISTANCE, 0)
        target.setGraphicsEffect(arriving)
        self._overlay, self._target = overlay, target

        def step(p: float) -> None:
            arriving.set_progress(p)
            leaving.set_progress(p)

        self._anim = _animate(self, 0.0, 1.0, 280, step, self._finish_transition)


# ------------------------------------------------------------------ animated button

_IDLE, _LOADING, _CHECK, _ERROR = range(4)
_MIN_LOADING_MS = 450


class AnimatedButton(QPushButton):
    """Grows a little on hover, shrinks on press, and can morph its text into a spinner and a check.

    feedback="auto": clicking runs a short spinner then a check (for handlers that finish at once).
    Otherwise the page calls begin() when work starts and finish(ok) when it ends.
    """

    REST, HOVER, PRESS = 0.97, 1.0, 0.94

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._scale = self.REST
        self._scale_anim: QVariantAnimation | None = None
        self._state = _IDLE
        self._morph = 0.0  # 0 = text, 1 = icon
        self._angle = 0.0
        self._check = 0.0
        self._began = 0.0
        self._finishing = False
        self._spin: QVariantAnimation | None = None
        self.clicked.connect(self._auto_feedback)

    # ---- scale
    def _scale_to(self, target: float) -> None:
        if not enabled():
            return
        if self._scale_anim is not None:
            self._scale_anim.stop()

        def set_scale(value: float) -> None:
            self._scale = value
            self.update()

        self._scale_anim = _animate(self, self._scale, target, 130, set_scale)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._scale_to(self.HOVER)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._scale_to(self.REST)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._state == _LOADING:
            event.accept()
            return
        self._scale_to(self.PRESS)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._state == _LOADING:
            event.accept()
            return
        self._scale_to(self.HOVER if self.underMouse() else self.REST)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if self._state == _LOADING and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        super().keyPressEvent(event)

    # ---- loading -> check -> text
    def set_feedback(self, mode: str) -> None:
        self.setProperty("feedback", mode)

    def is_busy(self) -> bool:
        return self._state != _IDLE

    def _auto_feedback(self) -> None:
        if self.property("feedback") == "auto" and self._state == _IDLE:
            self.begin()
            QTimer.singleShot(_MIN_LOADING_MS + 150, self, lambda: self.finish(True))

    def begin(self) -> None:
        if not enabled() or self._state != _IDLE:
            return
        self._state = _LOADING
        self._finishing = False
        self._began = time.monotonic()
        self._check = 0.0
        self._set_morph(0.0)
        _animate(self, 0.0, 1.0, 220, self._set_morph)
        self._spin = QVariantAnimation(self)
        self._spin.setStartValue(0.0)
        self._spin.setEndValue(360.0)
        self._spin.setDuration(850)
        self._spin.setLoopCount(-1)
        self._spin.valueChanged.connect(self._set_angle)
        self._spin.start()

    def finish(self, ok: bool = True) -> None:
        if self._state != _LOADING or self._finishing:
            return
        self._finishing = True
        wait = max(0, _MIN_LOADING_MS - int((time.monotonic() - self._began) * 1000))
        QTimer.singleShot(wait, self, lambda: self._show_result(ok))

    def _show_result(self, ok: bool) -> None:
        if self._spin is not None:
            self._spin.stop()
        self._state = _CHECK if ok else _ERROR
        _animate(self, 0.0, 1.0, 380, self._set_check)
        QTimer.singleShot(380 + 750, self, self._restore)

    def _restore(self) -> None:
        _animate(self, self._morph, 0.0, 240, self._set_morph, self._idle)

    def _idle(self) -> None:
        self._state = _IDLE
        self._check = 0.0
        self.update()

    def _set_morph(self, value: float) -> None:
        self._morph = value
        self.update()

    def _set_angle(self, value: float) -> None:
        self._angle = value
        self.update()

    def _set_check(self, value: float) -> None:
        self._check = value
        self.update()

    # ---- painting
    def paintEvent(self, event) -> None:  # noqa: N802
        if not enabled():
            super().paintEvent(event)
            return
        painter = QStylePainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        centre = QPointF(self.rect().center()) + QPointF(0.5, 0.5)
        painter.translate(centre)
        painter.scale(self._scale, self._scale)
        painter.translate(-centre)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        morphing = self._state != _IDLE or self._morph > 0.001
        if not morphing:
            painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
            return
        option.state |= QStyle.StateFlag.State_Enabled  # a busy button shouldn't look greyed out
        text = option.text
        option.text = ""
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        colour = self.palette().buttonText().color()
        rect = QRectF(self.rect())
        painter.setFont(self.font())
        painter.setPen(colour)
        painter.setOpacity(max(0.0, 1.0 - self._morph))
        painter.drawText(rect.translated(0, -8 * self._morph), Qt.AlignmentFlag.AlignCenter, text)
        painter.setOpacity(self._morph)
        painter.translate(rect.center() + QPointF(0, 8 * (1.0 - self._morph)))
        self._draw_icon(painter, colour)

    def _draw_icon(self, painter: QPainter, colour: QColor) -> None:
        pen = QPen(colour, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self._state == _LOADING or (self._state == _IDLE and self._morph > 0):
            painter.drawArc(QRectF(-8, -8, 16, 16), int(-self._angle * 16), 270 * 16)
            return
        if self._state == _CHECK:
            points = [QPointF(-6, 0.5), QPointF(-1.8, 4.7), QPointF(6.5, -4.5)]
        else:
            self._draw_cross(painter)
            return
        total = sum(math.dist((a.x(), a.y()), (b.x(), b.y())) for a, b in zip(points, points[1:]))
        remaining = total * self._check
        path = QPainterPath(points[0])
        for a, b in zip(points, points[1:]):
            length = math.dist((a.x(), a.y()), (b.x(), b.y()))
            if remaining >= length:
                path.lineTo(b)
                remaining -= length
            else:
                f = remaining / length
                path.lineTo(a + (b - a) * f)
                break
        painter.drawPath(path)

    def _draw_cross(self, painter: QPainter) -> None:
        reach = 5.5 * self._check
        painter.drawLine(QPointF(-reach, -reach), QPointF(reach, reach))
        painter.drawLine(QPointF(reach, -reach), QPointF(-reach, reach))
