from PySide6.QtCore import QEventLoop, QTimer


def wait_until(condition, timeout_ms=8000):
    loop = QEventLoop()
    poll = QTimer(interval=10)
    poll.timeout.connect(lambda: condition() and loop.quit())
    poll.start()
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    assert condition(), "timed out"
