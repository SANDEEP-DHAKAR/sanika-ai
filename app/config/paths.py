"""Where files live, both in development and in the packaged .exe."""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_NOTE = "data_location.txt"


def default_base_dir() -> Path:
    """Project folder in development, %LOCALAPPDATA% once packaged.

    build_exe.ps1 leaves a note beside the .exe, so that it keeps using the project's data.
    """
    if getattr(sys, "frozen", False):
        note = Path(sys.executable).with_name(DATA_NOTE)
        if note.is_file():
            folder = Path(note.read_text(encoding="utf-8-sig").strip())
            if folder.is_dir():
                return folder
        local = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(local) / "SANIKA_AI"
    return PROJECT_ROOT


@dataclass(frozen=True)
class AppPaths:
    base: Path

    @property
    def data(self) -> Path:
        return self.base / "data"

    @property
    def backups(self) -> Path:
        return self.data / "backups"

    @property
    def voices(self) -> Path:
        return self.data / "voices"

    @property
    def file_backups(self) -> Path:
        return self.data / "file_backups"

    @property
    def logs(self) -> Path:
        return self.base / "logs"

    @property
    def database(self) -> Path:
        return self.data / "sanika.db"

    @property
    def lock_file(self) -> Path:
        return self.data / "sanika.lock"

    def create(self) -> None:
        for folder in (self.data, self.backups, self.voices, self.logs):
            folder.mkdir(parents=True, exist_ok=True)
