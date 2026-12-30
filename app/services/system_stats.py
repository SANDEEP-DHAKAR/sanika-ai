"""Live readings for the System panel."""

from dataclasses import dataclass
from pathlib import Path

import psutil


@dataclass(frozen=True)
class SystemStats:
    cpu_percent: float
    memory_percent: float
    memory_free_gb: float
    disk_percent: float
    disk_free_gb: float


def read_stats(folder: Path) -> SystemStats:
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(str(folder))
    return SystemStats(
        cpu_percent=psutil.cpu_percent(None),
        memory_percent=memory.percent,
        memory_free_gb=memory.available / 1024**3,
        disk_percent=disk.percent,
        disk_free_gb=disk.free / 1024**3,
    )
