"""A round meter for a percentage."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QConicalGradient, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from app.ui.theme import DISPLAY_FONTS, color

START, SPAN = 225, 270  # degrees; open at the bottom


class Gauge(QWidget):
    def __init__(self, name: str) -> None:
        super().__init__()
        self._name = name
        self._value: int | None = None
        self.setFixedSize(68, 68)
        self.setAccessibleName(name)

    def set_value(self, percent: float) -> None:
        value = max(0, min(100, round(percent)))
        if value != self._value:
            self._value = value
            self.setAccessibleDescription(f"{value}%")
            self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        cap = (Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(QPen(color("line", 36), 4, *cap))
        p.drawArc(box, START * 16, -SPAN * 16)
        if self._value:
            if self._value >= 90:
                ink = QBrush(color("warn"))
            else:
                sweep = QConicalGradient(box.center(), START + 20)
                sweep.setColorAt(1, color("blue"))
                sweep.setColorAt(1 - SPAN / 360, color("cyan"))
                sweep.setColorAt(0, color("blue"))
                ink = QBrush(sweep)
            p.setPen(QPen(ink, 4, *cap))
            p.drawArc(box, START * 16, round(-SPAN * 16 * self._value / 100))
        font = QFont()
        font.setFamilies(DISPLAY_FONTS)
        font.setPixelSize(17)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(color("text"))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "–" if self._value is None else f"{self._value}")
