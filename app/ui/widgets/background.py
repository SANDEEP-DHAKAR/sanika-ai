"""Window background: black and navy with soft light, drawn once per size."""

import random

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from app.ui.theme import color

GRAIN = 128


def _grain() -> QPixmap:
    """Almost invisible noise. Without it, dark gradients show stripes."""
    rng = random.Random(3)
    data = bytearray()
    for _ in range(GRAIN * GRAIN):
        alpha = rng.randrange(0, 4)
        data += bytes((alpha, alpha, alpha, alpha))  # white, premultiplied
    image = QImage(bytes(data), GRAIN, GRAIN, QImage.Format.Format_ARGB32_Premultiplied)
    return QPixmap.fromImage(image)


class Background(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._cache = QPixmap()

    def paintEvent(self, event) -> None:
        ratio = self.devicePixelRatioF()
        size = self.size() * ratio
        if self._cache.size() != size:
            self._cache = QPixmap(size)
            self._cache.setDevicePixelRatio(ratio)
            self._draw(self._cache)
        QPainter(self).drawPixmap(0, 0, self._cache)

    def _draw(self, target: QPixmap) -> None:
        w, h = self.width(), self.height()
        p = QPainter(target)
        base = QLinearGradient(0, 0, w * 0.4, h)
        base.setColorAt(0, color("navy"))
        base.setColorAt(0.55, color("bg"))
        base.setColorAt(1, QColor("#03050C"))
        p.fillRect(self.rect(), base)
        p.setPen(Qt.PenStyle.NoPen)
        for x, y, rx, ry, name, alpha in (
            (0.38, 0.02, 0.50, 0.55, "blue", 58), (0.30, 0.10, 0.22, 0.30, "cyan", 26),
            (1.00, 0.95, 0.48, 0.60, "purple", 40), (0.05, 1.05, 0.34, 0.40, "blue", 34),
        ):
            p.save()
            p.translate(w * x, h * y)
            p.scale(max(1.0, w * rx), max(1.0, h * ry))
            light = QRadialGradient(QPointF(0, 0), 1)
            for stop, part in ((0, 1.0), (0.35, 0.62), (0.7, 0.18), (1, 0.0)):  # no visible edge
                light.setColorAt(stop, color(name, round(alpha * part)))
            p.setBrush(light)
            p.drawEllipse(QPointF(0, 0), 1, 1)
            p.restore()
        p.drawTiledPixmap(self.rect(), _grain())
        p.end()
