"""Sanika's animated portrait, drawn with vector paths in a 200 x 200 space.

She stands in front of a halo that moves with the real loudness of the voice. The light
comes from the upper left (cyan) and from behind on the right (purple).
"""

import math
import random
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy

from app.core.assistant_state import AssistantState
from app.ui.theme import color
from app.ui.widgets.animated import AnimatedWidget

# Halo colour and speed for each state.
STATE_STYLE = {
    AssistantState.OFFLINE: ("blue", 0.35),
    AssistantState.IDLE: ("cyan", 0.6),
    AssistantState.LISTENING: ("ok", 1.4),
    AssistantState.THINKING: ("purple", 2.6),
    AssistantState.WRITING: ("cyan", 1.6),
    AssistantState.SPEAKING: ("cyan", 1.6),
}
BLINK_SECONDS = 0.18
HALO = QPointF(100, 96)
RADIUS = 80
TICKS = 120
SHADES = 240
OPEN_FROM = 45  # degrees; the halo is open where her shoulders are
NO_PEN = Qt.PenStyle.NoPen
ROUND = (Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)


def _path(start: tuple, *curves: tuple, close: bool = True) -> QPainterPath:
    """Each curve is (control 1, control 2, end) as six numbers."""
    path = QPainterPath(QPointF(*start))
    for c in curves:
        path.cubicTo(*c)
    if close:
        path.closeSubpath()
    return path


FACE = _path(
    (100, 44),
    (117, 44, 125.5, 58, 125, 78), (124.6, 90, 121, 101, 114, 111),
    (109, 118, 104.5, 122.5, 100, 122.5), (95.5, 122.5, 91, 118, 86, 111),
    (79, 101, 75.4, 90, 75, 78), (74.5, 58, 83, 44, 100, 44),
)
NECK = _path(
    (87.5, 104),
    (88.5, 122, 89, 134, 80, 146), (88, 160, 112, 160, 120, 146),
    (111, 134, 111.5, 122, 112.5, 104), (106, 112, 94, 112, 87.5, 104),
)
SUIT = _path(
    (86.5, 133),
    (84, 145, 66, 149, 50, 155), (34, 161, 27, 176, 24, 204), (80, 206, 120, 206, 176, 204),
    (173, 176, 166, 161, 150, 155), (134, 149, 116, 145, 113.5, 133), (107, 141, 93, 141, 86.5, 133),
)
# Each lock of hair is a band between two lines, given as start, then two curves.
Line = tuple[tuple[float, float], ...]
LOCKS_BACK: tuple[tuple[Line, Line], ...] = (
    (((100, 34), (76, 36), (66, 60), (68, 92), (69, 122), (66, 146), (72, 176)),
     ((98, 27), (62, 24), (55, 58), (57, 92), (58, 124), (40, 146), (44, 184))),
    (((100, 34), (124, 36), (134, 60), (132, 92), (131, 122), (134, 146), (128, 176)),
     ((102, 27), (138, 24), (145, 58), (143, 92), (142, 124), (160, 146), (156, 184))),
)
LOCKS_FRONT: tuple[tuple[Line, Line], ...] = (
    (((91, 45), (83, 50), (76.5, 62), (76, 80), (74.5, 102), (85, 124), (71, 166)),
     ((92, 27), (65, 27), (58, 58), (59.5, 86), (62, 118), (39, 134), (57, 188))),
    (((91, 45), (104, 52), (121, 58), (124, 80), (125.5, 102), (115, 124), (129, 168)),
     ((92, 27), (135, 23), (143, 58), (140.5, 86), (138, 118), (161, 134), (143, 190))),
)


class Avatar(AnimatedWidget):
    def __init__(self) -> None:
        super().__init__()
        self._state = AssistantState.OFFLINE
        self._angle = 0.0
        self._target = self._level = 0.0
        self._next_blink = 2.5
        self._portrait = QPixmap()
        self._glow, self._glow_name = QPixmap(), ""
        self._sharpen = QTimer(self, singleShot=True, interval=120)
        self._sharpen.timeout.connect(self._redraw)
        self.setMinimumSize(110, 110)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Sanika")

    def set_state(self, state: AssistantState) -> None:
        self._state = state
        if state not in (AssistantState.LISTENING, AssistantState.SPEAKING):
            self._target = 0.0
        self.update()

    def set_level(self, level: float) -> None:
        """Loudness from 0 to 1."""
        self._target = max(0.0, min(1.0, level))

    def calm(self) -> bool:
        return self._state in (AssistantState.IDLE, AssistantState.OFFLINE) and self._level < 0.02

    def advance(self, step: float) -> None:
        self._angle = (self._angle + step * 40 * STATE_STYLE[self._state][1]) % 360
        self._level += (self._target - self._level) * min(1.0, step * 12)
        if self.clock > self._next_blink + BLINK_SECONDS:
            self._next_blink = self.clock + random.uniform(2.5, 6.0)

    def _eye_openness(self) -> float:
        progress = (self.clock - self._next_blink) / BLINK_SECONDS
        return abs(2 * progress - 1) if 0 <= progress <= 1 else 1.0

    def _pixels(self) -> int:
        return max(1, round(min(self.width(), self.height()) * self.devicePixelRatioF()))

    def _redraw(self) -> None:
        self._portrait = render_portrait(self._pixels())
        self.update()

    def paintEvent(self, _event) -> None:
        side = min(self.width(), self.height())
        if self._portrait.isNull():
            self._portrait = render_portrait(self._pixels())
        elif self._portrait.width() != self._pixels() and not self._sharpen.isActive():
            self._sharpen.start()  # while the size is changing, the old picture is scaled

        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        left, top = (self.width() - side) // 2, (self.height() - side) // 2
        # Breathing, in whole screen pixels: copying a picture is far cheaper than resampling it.
        ratio = self.devicePixelRatioF()
        breath = round(math.sin(self.clock * 1.4) * 0.7 * side / 200 * ratio) / ratio
        p.save()
        p.translate(left, top)
        p.scale(side / 200, side / 200)
        self._draw_halo(p)
        p.restore()
        if self._portrait.width() == self._pixels():
            self._portrait.setDevicePixelRatio(ratio)
            p.drawPixmap(QPointF(left, top + breath), self._portrait)
        else:
            p.drawPixmap(QRectF(left, top + breath, side, side), self._portrait,
                         QRectF(self._portrait.rect()))
        p.translate(left, top + breath)
        p.scale(side / 200, side / 200)
        draw_eyes(p, self._eye_openness())
        opening = 0.0
        if self._state is AssistantState.SPEAKING:
            opening = 2.4 * abs(math.sin(self.clock * 9) * math.sin(self.clock * 3.7))
        draw_mouth(p, opening)

    def _draw_halo(self, p: QPainter) -> None:
        name, _ = STATE_STYLE[self._state]
        pulse = 0.5 + 0.5 * math.sin(self.clock * 1.6)
        if self._glow_name != name:
            self._glow, self._glow_name = _render_glow(name), name
        p.setOpacity(min(1.0, 0.62 + 0.18 * pulse + 0.3 * self._level))
        p.drawPixmap(QRectF(HALO.x() - 98, HALO.y() - 98, 196, 196), self._glow, QRectF(self._glow.rect()))
        p.setOpacity(1.0)

        # The ring and its fine rays share one colour per ray. The colours travel around.
        p.setBrush(Qt.BrushStyle.NoBrush)
        colors = _sweep_colors(name)
        step = 360 / TICKS
        turned = self._angle / 360
        box = QRectF(HALO.x() - RADIUS, HALO.y() - RADIUS, RADIUS * 2, RADIUS * 2)
        ring = QPen(Qt.GlobalColor.white, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
        ray = QPen(Qt.GlobalColor.white, 0.75, *ROUND)
        for i in range(TICKS):
            if OPEN_FROM < i * 360 / TICKS < 180 - OPEN_FROM:
                continue
            tint = colors[int((1 - i / TICKS - turned) * SHADES) % SHADES]
            ring.setColor(tint)
            p.setPen(ring)
            p.drawArc(box, round(-(i + 0.5) * step * 16) - 1, round(step * 16) + 2)
            ray.setColor(tint)
            p.setPen(ray)
            angle = math.tau * i / TICKS
            wave = 0.5 + 0.5 * math.sin(self.clock * 7 + i * 0.9) * math.sin(self.clock * 3.1 + i * 0.37)
            idle = 0.5 + 0.5 * math.sin(self.clock * 1.2 + i * math.tau * 3 / TICKS)
            length = 0.8 + 1.6 * idle + 10 * self._level * wave
            x, y = math.cos(angle), math.sin(angle)
            p.drawLine(QPointF(HALO.x() + x * 83.5, HALO.y() + y * 83.5),
                       QPointF(HALO.x() + x * (83.5 + length), HALO.y() + y * (83.5 + length)))


def _render_glow(name: str) -> QPixmap:
    pixmap = QPixmap(320, 320)  # soft, so it can be stretched
    pixmap.fill(Qt.GlobalColor.transparent)
    glow = QRadialGradient(160, 160, 160)
    for stop, tint, alpha in ((0, name, 120), (0.5, "blue", 58), (0.82, name, 48), (1, name, 0)):
        glow.setColorAt(stop, color(tint, alpha))
    p = QPainter(pixmap)
    p.fillRect(pixmap.rect(), glow)
    p.end()
    return pixmap


@lru_cache
def _sweep_colors(name: str) -> list[QColor]:
    """The colours once around the ring."""
    stops = [color(name, 255), color("blue", 100), color("purple", 235), color("blue", 80), color(name, 255)]
    result = []
    for i in range(SHADES):
        part, t = divmod(i / SHADES * 4, 1)
        a, b = stops[int(part)], stops[int(part) + 1]
        result.append(QColor(*(round(x + (y - x) * t) for x, y in zip(a.getRgb(), b.getRgb()))))
    return result


def draw_eyes(p: QPainter, openness: float) -> None:
    for side, x in ((-1, 88.3), (1, 111.7)):
        p.save()
        p.translate(x, 83.6)
        p.scale(side, 1)  # the outer corner is always at +x
        lid = 3.9 * openness
        eye = _path((-5.9, 1.5), (-3.6, -lid * 0.9, 2.6, -lid * 1.12, 6.8, -0.9),
                    (4.4, lid * 0.62, -2.6, lid * 0.8, -5.9, 1.5))
        p.setPen(NO_PEN)
        white = QLinearGradient(0, -3, 0, 3)
        white.setColorAt(0, QColor("#A9B4CF"))
        white.setColorAt(0.6, QColor("#EEF3FC"))
        p.setBrush(white)
        p.drawPath(eye)
        if openness > 0.2:
            p.save()
            p.setClipPath(eye, Qt.ClipOperation.IntersectClip)
            iris = QRadialGradient(0.5, 0.6, 3.1, 0.5, 1.4)
            iris.setColorAt(0, QColor("#5FB7D9"))
            iris.setColorAt(0.55, QColor("#256A94"))
            iris.setColorAt(1, QColor("#0B2038"))
            p.setBrush(iris)
            p.drawEllipse(QPointF(0.5, -0.5), 3.05, 3.05)
            p.setBrush(QColor("#050B16"))
            p.drawEllipse(QPointF(0.5, -0.5), 1.35, 1.35)
            p.setBrush(QColor(255, 255, 255, 235))
            p.drawEllipse(QPointF(0.5 - 0.95 * side, -1.6), 0.62, 0.62)  # one light, same side
            p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        dark = QColor("#120A20")
        lash = _path((-5.9, 1.5), (-3.6, -lid * 0.9, 2.6, -lid * 1.12, 8.3, -2.3), close=False)
        p.setPen(QPen(dark, 1.15, *ROUND))
        p.drawPath(lash)
        p.setPen(QPen(QColor(90, 45, 60, 120), 0.5, *ROUND))
        p.drawPath(_path((-3.4, 1.9), (-1, 2.9, 3.4, 2.4, 6.4, -0.4), close=False))
        p.setPen(QPen(QColor(120, 65, 75, 150), 0.6, *ROUND))
        p.drawPath(_path((-4.8, -2.7), (-2, -5.6, 3.4, -6, 7.6, -3.8), close=False))
        p.restore()


def draw_mouth(p: QPainter, opening: float) -> None:
    p.setPen(NO_PEN)
    y = 107.4  # the corners are a little higher: a slight smile
    if opening > 0.2:
        p.setBrush(QColor("#3C1022"))
        p.drawEllipse(QPointF(100, y + 0.7 + opening / 2), 5.4, opening / 2 + 0.8)
    upper = _path((91.6, y - 0.9), (95, y - 1.5, 97.6, y - 3, 98.8, y - 2.5),
                  (99.4, y - 2.1, 100.6, y - 2.1, 101.2, y - 2.5), (102.4, y - 3, 105, y - 1.5, 108.4, y - 0.9),
                  (104, y + 1.2, 96, y + 1.2, 91.6, y - 0.9))
    low = y + opening
    lower = _path((92, y - 0.7 + opening * 0.3), (96, low + 1.2, 104, low + 1.2, 108, y - 0.7 + opening * 0.3),
                  (104.6, low + 4.9, 95.4, low + 4.9, 92, y - 0.7 + opening * 0.3))
    p.setBrush(QColor("#A8465E"))
    p.drawPath(upper)
    shade = QLinearGradient(0, low, 0, low + 4.4)
    shade.setColorAt(0, QColor("#B9546C"))
    shade.setColorAt(1, QColor("#D27A8A"))
    p.setBrush(shade)
    p.drawPath(lower)
    if opening <= 0.2:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(90, 24, 46, 190), 0.55, *ROUND))
        p.drawPath(_path((91.2, y - 1.1), (96, y + 1.2, 104, y + 1.2, 108.8, y - 1.1), close=False))
        p.setPen(NO_PEN)
    p.setBrush(QColor(255, 225, 230, 70))
    p.drawEllipse(QPointF(98.6, low + 2.5), 2.6, 0.6)


def _between(a: Line, b: Line, t: float) -> QPainterPath:
    q = [(ax + (bx - ax) * t, ay + (by - ay) * t) for (ax, ay), (bx, by) in zip(a, b)]
    return _path(q[0], (*q[1], *q[2], *q[3]), (*q[4], *q[5], *q[6]), close=False)


def _draw_lock(p: QPainter, inner: Line, outer: Line, strands: int, rng: random.Random,
               light: float) -> None:
    """Silky hair: many thin lines from one edge of the lock to the other."""
    solid = _between(inner, outer, 0)
    back = _between(inner, outer, 1).toReversed()
    solid.connectPath(back)
    solid.closeSubpath()
    p.setPen(NO_PEN)
    base = QLinearGradient(0, 140, 0, 186)
    base.setColorAt(0, QColor(13, 10, 32, 255))
    base.setColorAt(1, QColor(13, 10, 32, 0))
    p.setBrush(base)
    p.drawPath(solid)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for i in range(strands):
        t = (i + rng.uniform(0, 0.9)) / strands
        # Waves of brighter and darker bundles.
        shine = light * (0.35 + 0.65 * max(0.0, math.sin(t * 9.5 + 0.6)) ** 1.5) * rng.uniform(0.6, 1)
        ink = QLinearGradient(0, 28, 0, 184)
        for stop, r, g, b, alpha in ((0, 44, 34, 84, 110), (0.16, 128, 142, 226, 185), (0.4, 58, 46, 116, 120),
                                     (0.68, 104, 88, 196, 165), (0.86, 66, 66, 170, 100), (1, 50, 60, 160, 0)):
            ink.setColorAt(stop, QColor(r, g, b, int(alpha * shine)))
        p.setPen(QPen(QBrush(ink), rng.uniform(0.35, 0.9), *ROUND))
        p.drawPath(_between(inner, outer, t))


def render_portrait(pixels: int) -> QPixmap:
    """Everything that never moves, drawn once per size."""
    pixmap = QPixmap(pixels, pixels)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(pixels / 200, pixels / 200)
    rng = random.Random(7)  # the same hair every time
    for inner, outer in LOCKS_BACK:
        _draw_lock(p, inner, outer, 46, rng, 0.55)
    _draw_neck_and_suit(p)
    _draw_face(p)
    for inner, outer in LOCKS_FRONT:
        _draw_lock(p, inner, outer, 84, rng, 1.0)
    # Light from behind along the outer edge of the hair.
    p.setBrush(Qt.BrushStyle.NoBrush)
    for (_, outer), tint in zip(LOCKS_FRONT, ("cyan", "purple")):
        for width, alpha in ((3.2, 26), (1.6, 60), (0.6, 210)):
            rim = QLinearGradient(0, 26, 0, 176)
            rim.setColorAt(0, color(tint, int(alpha * 0.5)))
            rim.setColorAt(0.35, color(tint, alpha))
            rim.setColorAt(1, color(tint, 0))
            p.setPen(QPen(QBrush(rim), width, *ROUND))
            p.drawPath(_between(outer, outer, 0))
    # She dissolves into the background instead of ending in a hard line.
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    fade = QLinearGradient(0, 150, 0, 197)
    fade.setColorAt(0, QColor(0, 0, 0, 255))
    fade.setColorAt(1, QColor(0, 0, 0, 0))
    p.fillRect(QRectF(0, 0, 200, 200), fade)
    p.end()
    return pixmap


def _draw_neck_and_suit(p: QPainter) -> None:
    p.setPen(NO_PEN)
    skin = QLinearGradient(82, 0, 118, 0)
    skin.setColorAt(0, QColor("#C99184"))
    skin.setColorAt(0.45, QColor("#B97E77"))
    skin.setColorAt(1, QColor("#6E4660"))
    p.setBrush(skin)
    p.drawPath(NECK)
    p.save()
    p.setClipPath(NECK)
    shadow = QLinearGradient(0, 112, 0, 138)  # cast by the chin
    shadow.setColorAt(0, QColor(40, 14, 44, 215))
    shadow.setColorAt(1, QColor(40, 14, 44, 0))
    p.fillRect(QRectF(70, 100, 60, 50), shadow)
    p.restore()

    cloth = QLinearGradient(30, 140, 170, 200)
    cloth.setColorAt(0, QColor("#22346F"))
    cloth.setColorAt(0.4, QColor("#111B42"))
    cloth.setColorAt(1, QColor("#1D1646"))
    p.setBrush(cloth)
    p.drawPath(SUIT)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for width, alpha in ((2.6, 40), (0.7, 230)):  # light on the collar and shoulders
        p.setPen(QPen(color("cyan", alpha), width, *ROUND))
        p.drawPath(_path((86.5, 133), (93, 141, 107, 141, 113.5, 133), close=False))
        p.drawPath(_path((100, 139.2), (100, 160, 100, 180, 100, 200), close=False))
        p.setPen(QPen(color("cyan", int(alpha * 0.6)), width, *ROUND))
        p.drawPath(_path((86.5, 133), (84, 145, 66, 149, 50, 155), (34, 161, 27, 176, 24, 204), close=False))
        p.setPen(QPen(color("purple", int(alpha * 0.7)), width, *ROUND))
        p.drawPath(_path((113.5, 133), (116, 145, 134, 149, 150, 155), (166, 161, 173, 176, 176, 204),
                         close=False))


def _draw_face(p: QPainter) -> None:
    p.setPen(NO_PEN)
    skin = QLinearGradient(76, 60, 126, 104)
    for stop, tint in ((0, "#F3CDB9"), (0.45, "#E6B29F"), (0.8, "#BE8280"), (1, "#8E5C74")):
        skin.setColorAt(stop, QColor(tint))
    p.setBrush(skin)
    p.drawPath(FACE)
    p.save()
    p.setClipPath(FACE)

    def soft(x: float, y: float, rx: float, ry: float, tint: QColor) -> None:
        p.save()
        p.translate(x, y)
        p.scale(rx, ry)
        spot = QRadialGradient(0, 0, 1)
        spot.setColorAt(0, tint)
        clear = QColor(tint)
        clear.setAlpha(0)
        spot.setColorAt(1, clear)
        p.setBrush(spot)
        p.drawEllipse(QPointF(0, 0), 1, 1)
        p.restore()

    soft(100, 48, 34, 17, QColor(52, 20, 52, 190))  # shadow of the hair
    soft(76, 66, 9, 40, QColor(52, 20, 52, 120))
    soft(126, 84, 13, 46, QColor(62, 26, 78, 150))
    for x in (88, 112):  # around the eyes
        soft(x, 82, 11, 7, QColor(110, 52, 66, 95))
    soft(84, 97, 9, 7, QColor(226, 104, 112, 70))  # cheeks
    soft(116, 97, 9, 7, QColor(210, 84, 110, 60))
    soft(84, 92, 7, 4, QColor(255, 240, 228, 90))
    soft(104.4, 92, 3.6, 13, QColor(120, 58, 70, 95))  # side of the nose
    soft(99.2, 88, 1.7, 13, QColor(255, 244, 234, 120))
    soft(99.4, 98, 2.4, 2, QColor(255, 246, 238, 130))
    soft(100, 112.6, 6, 1.8, QColor(120, 55, 70, 110))  # under the lip
    soft(98.5, 117, 5, 3, QColor(255, 236, 224, 70))
    soft(103, 124, 18, 9, QColor(92, 40, 66, 120))  # jaw
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(110, 48, 58, 170), 0.7, *ROUND))
    p.drawPath(_path((97, 100), (97.6, 101.2, 98.6, 101.2, 99.2, 100.8), close=False))
    p.drawPath(_path((100.8, 100.8), (101.4, 101.2, 102.4, 101.2, 103, 100), close=False))
    p.restore()

    p.setPen(NO_PEN)
    for side in (-1, 1):
        x = 100
        brow = _path((x + side * 6.4, 76.3), (x + side * 10, 74, x + side * 15.4, 71.8, x + side * 20.8, 76.2),
                     (x + side * 15.4, 73.6, x + side * 10.4, 75.6, x + side * 6.4, 76.3))
        p.setBrush(QColor(44, 24, 48, 215))
        p.drawPath(brow)
