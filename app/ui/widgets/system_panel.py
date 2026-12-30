"""Live CPU, memory and disk meters plus the state of each service."""

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from app.services.health import Check, Status, run_checks
from app.services.sync import SyncResult
from app.services.system_stats import SystemStats, read_stats
from app.ui.widgets.basic import Card, icon_button, label, restyle
from app.ui.widgets.gauge import Gauge

SERVICES = {"Local database": "Database", "AI brain": "AI brain", "Local AI (Ollama)": "Ollama"}
TONES = {Status.OK: "ok", Status.INFO: "info", Status.WARN: "warn", Status.FAIL: "fail"}


class SystemPanel(Card):
    def __init__(self, ctx, tasks, request_sync) -> None:
        super().__init__()
        self._ctx, self._tasks, self._request_sync = ctx, tasks, request_sync
        self._folder: Path = ctx.paths.data
        self._reading = False

        header = QHBoxLayout()
        header.addWidget(label("System", "h2"), 1)
        self.refresh_button = icon_button("refresh", "Check services and sync now", 32)
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button)
        self.body.addLayout(header)

        meters = QHBoxLayout()
        meters.setSpacing(4)
        self._meters = {name: self._add_meter(meters, name) for name in ("CPU", "Memory", "Disk")}
        self.body.addLayout(meters)
        self.body.addSpacing(6)
        self.services = {name: self._add_service(name)
                         for name in (*SERVICES.values(), "TiDB Cloud")}
        self.message = label("", "small", wrap=True)
        self.body.addWidget(self.message)

        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._read)

    @staticmethod
    def _add_meter(row: QHBoxLayout, name: str) -> tuple[Gauge, object]:
        column = QVBoxLayout()
        column.setSpacing(1)
        gauge = Gauge(name)
        column.addWidget(gauge, 0, Qt.AlignmentFlag.AlignHCenter)
        title = label(f"{name} %")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        value = label("", "small")
        value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(title)
        column.addWidget(value)
        row.addLayout(column, 1)
        return gauge, value

    def _add_service(self, name: str):
        row = QHBoxLayout()
        row.addWidget(label(name, "muted"), 1)
        value = label("Checking", "small")
        row.addWidget(value)
        self.body.addLayout(row)
        return value

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._read()
        self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _read(self) -> None:
        if self._reading or self.window().isMinimized():
            return
        self._reading = True
        self._tasks.run(lambda: read_stats(self._folder), self._show_stats, self._stats_failed)

    def _stats_failed(self, _error: Exception) -> None:
        self._reading = False

    def _show_stats(self, s: SystemStats) -> None:
        self._reading = False
        for name, percent, text in (
            ("CPU", s.cpu_percent, "in use"),
            ("Memory", s.memory_percent, f"{s.memory_free_gb:.1f} GB free"),
            ("Disk", s.disk_percent, f"{s.disk_free_gb:.0f} GB free"),
        ):
            gauge, value = self._meters[name]
            gauge.set_value(percent)
            value.setText(text)

    def refresh(self) -> None:
        self.refresh_button.setEnabled(False)
        self._tasks.run(lambda: run_checks(self._ctx), self._show_checks, self._checks_failed)
        self._request_sync()

    def _checks_failed(self, _error: Exception) -> None:
        self.refresh_button.setEnabled(True)

    def _show_checks(self, checks: list[Check]) -> None:
        self.refresh_button.setEnabled(True)
        words = {Status.OK: "Ready", Status.INFO: "Not set up", Status.WARN: "Warning",
                 Status.FAIL: "Problem"}
        for check in checks:
            if check.name in SERVICES:
                self._set(SERVICES[check.name], words[check.status], TONES[check.status], check.detail)

    def show_sync(self, result: SyncResult) -> None:
        if result.ok:
            text, tone = "Synced", "ok"
        elif self._ctx.sync.enabled:
            text, tone = "Waiting", "warn"
        else:
            text, tone = "Not set up", "info"
        self._set("TiDB Cloud", text, tone, result.message)
        self.message.setText("" if result.ok else result.message)
        self.message.setVisible(not result.ok)

    def _set(self, name: str, text: str, tone: str, tooltip: str) -> None:
        value = self.services[name]
        value.setText(text)
        value.setToolTip(tooltip)
        restyle(value, "tone", tone)
