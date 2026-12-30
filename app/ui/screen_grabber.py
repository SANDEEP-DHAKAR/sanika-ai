"""Takes a screenshot for a worker thread. Only the UI thread may read the screen."""

from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtGui import QGuiApplication


class ScreenGrabber(QObject):
    _wanted = Signal(str, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._wanted.connect(self._grab)

    def save(self, file: Path) -> bool:
        """Called from a worker thread."""
        done: Future = Future()
        self._wanted.emit(str(file), done)
        try:
            return done.result(10)
        except FutureTimeout:
            return False

    @Slot(str, object)
    def _grab(self, file: str, done: Future) -> None:
        screen = QGuiApplication.primaryScreen()
        done.set_result(bool(screen) and screen.grabWindow(0).save(file))
