"""Base class for moving widgets. Uses no CPU while it cannot be seen."""

import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget

from app.ui.theme import animations_enabled

FRAME_MS = 33  # about 30 frames per second
AWAY_MS = 400  # how often to look whether the user is back
CALM_MS = 80  # slow movement needs fewer frames, which keeps the laptop cool


class AnimatedWidget(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.clock = 0.0  # seconds of visible animation
        self._last = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    def _tick(self) -> None:
        now = time.monotonic()
        # Capped, so nothing jumps after the laptop wakes from sleep.
        step = min(now - self._last, 0.15)
        self._last = now
        if self.window().isMinimized():
            return
        if self.calm() and not self.window().isActiveWindow():
            self._timer.setInterval(AWAY_MS)  # another app is in front: stand still
            return
        self.clock += step
        self.advance(step)
        self.update()
        wanted = CALM_MS if self.calm() else FRAME_MS
        if self._timer.interval() != wanted:
            self._timer.setInterval(wanted)

    def calm(self) -> bool:
        """Override to save power while little moves."""
        return False

    def advance(self, step: float) -> None:
        """Override to update values before painting."""

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if animations_enabled():
            self._last = time.monotonic()
            self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)
