"""Runs slow work off the UI thread and returns the result to it."""

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from app.core.errors import SanikaError

log = logging.getLogger(__name__)


class _Signals(QObject):
    finished = Signal(object, object)  # result, error


class _Task(QRunnable):
    def __init__(self, work: Callable[[], Any]) -> None:
        super().__init__()
        self.setAutoDelete(False)  # Python owns it, see TaskRunner._active
        self.work = work
        self.signals = _Signals()

    def run(self) -> None:
        result, error = None, None
        try:
            result = self.work()
        except SanikaError as exc:
            log.warning("%s", exc)
            error = exc
        except Exception as exc:
            log.exception("Background task failed")
            error = exc
        self.signals.finished.emit(result, error)


class _Receiver(QObject):
    """Lives on the UI thread, so Qt delivers the result there."""

    def __init__(self, runner: "TaskRunner", task: _Task, on_done, on_error) -> None:
        super().__init__(runner)
        self._runner, self._task = runner, task
        self._on_done, self._on_error = on_done, on_error
        task.signals.finished.connect(self.receive)

    @Slot(object, object)
    def receive(self, result: Any, error: Exception | None) -> None:
        self._runner.forget(self)
        if self._runner.stopped:
            return
        if error is None:
            self._on_done(result)
        elif self._on_error:
            self._on_error(error)


class TaskRunner(QObject):
    def __init__(self, parent: QObject | None = None, threads: int = 4) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(threads)
        self._active: set[_Receiver] = set()
        self.stopped = False

    def run(self, work: Callable[[], Any], on_done: Callable[[Any], None],
            on_error: Callable[[Exception], None] | None = None) -> None:
        if self.stopped:
            return
        task = _Task(work)
        self._active.add(_Receiver(self, task, on_done, on_error))
        self._pool.start(task)

    def forget(self, receiver: _Receiver) -> None:
        self._active.discard(receiver)
        receiver.deleteLater()

    def stop(self, timeout_ms: int = 15_000, drop_waiting: bool = True) -> bool:
        """Let running tasks finish. Waiting ones are dropped unless told otherwise."""
        self.stopped = True
        if drop_waiting:
            self._pool.clear()
        return self._pool.waitForDone(timeout_ms)
