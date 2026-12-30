"""The mark next to the name: a voice wave inside an open ring."""

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from app.ui.theme import color


class Logo(QWidget):
    def __init__(self, size: int = 34) -> None:
        super().__init__()
        self.setFixedSize(size, size)
        self.setAccessibleName("Sanika logo")

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(self.width() / 34, self.height() / 34)
        ink = QLinearGradient(3, 3, 31, 31)
        for stop, name in ((0, "cyan"), (0.55, "blue"), (1, "purple")):
            ink.setColorAt(stop, color(name))
        p.setPen(QPen(QBrush(ink), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(QRectF(3, 3, 28, 28), 20 * 16, 300 * 16)
        wave = QPainterPath()
        for i in range(25):
            x = i / 24
            y = 17 + 6.2 * math.sin(math.pi * x) * math.sin(math.tau * 1.5 * x)
            point = QPointF(9 + 16 * x, y)
            wave.lineTo(point) if i else wave.moveTo(point)
        p.drawPath(wave)
