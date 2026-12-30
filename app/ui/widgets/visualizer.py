"""Voice waves, moved by the real loudness of the microphone or of Sanika's voice."""

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy

from app.core.assistant_state import AssistantState
from app.ui.theme import color
from app.ui.widgets.animated import AnimatedWidget

ACTIVE = (AssistantState.LISTENING, AssistantState.SPEAKING)
MAX_WIDTH = 420
POINTS = 48
# Colour, line width, speed, waves across, height
WAVES = (("purple", 1.1, 1.3, 2.1, 0.62), ("blue", 1.3, -1.7, 1.6, 0.8), ("cyan", 1.9, 2.1, 1.25, 1.0))


class Visualizer(AnimatedWidget):
    def __init__(self) -> None:
        super().__init__()
        self._target = self._level = 0.0
        self._state = AssistantState.OFFLINE
        self.setFixedHeight(46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Voice level")

    def set_state(self, state: AssistantState) -> None:
        self._state = state
        if state not in ACTIVE:
            self._target = 0.0
        self.update()

    def set_level(self, level: float) -> None:
        """Loudness from 0 to 1."""
        self._target = max(0.0, min(1.0, level))

    def calm(self) -> bool:
        return self._state not in ACTIVE and self._level < 0.02

    def advance(self, step: float) -> None:
        self._level += (self._target - self._level) * min(1.0, step * 14)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        width, middle = min(self.width(), MAX_WIDTH), self.height() / 2
        strength = 1.0 if self._state in ACTIVE else 0.6
        for name, line, speed, count, share in WAVES:
            reach = (2.2 + (middle - 4) * self._level) * share
            path = QPainterPath()
            for i in range(POINTS + 1):
                x = i / POINTS
                calm = math.sin(math.pi * x) ** 2  # flat at both ends
                y = calm * reach * math.sin(math.tau * count * x + self.clock * speed * 2.2)
                point = QPointF(x * width, middle + y)
                path.lineTo(point) if i else path.moveTo(point)
            ink = QLinearGradient(0, 0, width, 0)
            for stop, alpha in ((0, 0), (0.25, 210), (0.6, 210), (1, 0)):
                ink.setColorAt(stop, color(name, round(alpha * strength)))
            p.setPen(QPen(QBrush(ink), line, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
