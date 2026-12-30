"""Self-checks shown at startup and by the --check command."""

import logging
import platform
import socket
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

import psutil

from app.database.backup import list_backups

if TYPE_CHECKING:
    from app.core.context import AppContext

log = logging.getLogger(__name__)
GB = 1024**3


class Status(Enum):
    OK = "OK"
    INFO = "INFO"  # optional and not set up
    WARN = "WARN"
    FAIL = "FAIL"


@dataclass(frozen=True)
class Check:
    name: str
    status: Status
    detail: str


def _python(_: "AppContext") -> tuple[Status, str]:
    return Status.OK, platform.python_version()


def _storage(ctx: "AppContext") -> tuple[Status, str]:
    with tempfile.TemporaryFile(dir=ctx.paths.data) as f:
        f.write(b"ok")
    free = psutil.disk_usage(str(ctx.paths.data)).free / GB
    return (Status.OK if free > 5 else Status.WARN), f"Writable, {free:.0f} GB free"


def _database(ctx: "AppContext") -> tuple[Status, str]:
    if not ctx.db.quick_check():
        return Status.FAIL, "Damaged. Restore a file from data/backups."
    return Status.OK, f"Healthy, {len(list_backups(ctx.paths.backups))} backup(s)"


def _memory(_: "AppContext") -> tuple[Status, str]:
    mem = psutil.virtual_memory()
    detail = f"{mem.available / GB:.1f} GB free of {mem.total / GB:.1f} GB"
    return (Status.OK if mem.available > 2 * GB else Status.WARN), detail


def _ai(ctx: "AppContext") -> tuple[Status, str]:
    problem = ctx.ai.problem()
    return (Status.INFO, problem) if problem else (Status.OK, "Set up")


def _ollama(_: "AppContext") -> tuple[Status, str]:
    try:
        with socket.create_connection(("127.0.0.1", 11434), timeout=0.5):
            return Status.OK, "Running"
    except OSError:
        return Status.INFO, "Not running (optional)"


CHECKS: list[tuple[str, Callable[["AppContext"], tuple[Status, str]]]] = [
    ("Python", _python),
    ("Storage", _storage),
    ("Local database", _database),
    ("Memory", _memory),
    ("AI brain", _ai),
    ("Local AI (Ollama)", _ollama),
]


def run_checks(ctx: "AppContext") -> list[Check]:
    results = []
    for name, check in CHECKS:
        try:
            status, detail = check(ctx)
        except Exception as exc:  # one broken check must not hide the others
            log.exception("Health check failed: %s", name)
            status, detail = Status.FAIL, type(exc).__name__
        results.append(Check(name, status, detail))
    return results


def check_voice(ctx: "AppContext") -> Check:
    """Really makes a little sound with each voice. Takes seconds, so only for --check."""
    from app.services.preferences import VoicePreferences
    from app.voice.voice_files import HINDI

    made, failed = [], []
    natural = VoicePreferences.load(ctx.db).natural_voice
    for name, text, voice in (("natural", "नमस्ते", natural), ("Hindi", "नमस्ते", ""), ("Windows", "Hello", "")):
        if name == "natural" and not (natural and ctx.voice.synthesizer().has_natural()):
            continue
        if name == "Hindi" and not HINDI.is_installed(ctx.voice.voices_dir):
            continue
        try:
            sound = ctx.voice.synthesizer().speak(text, natural_voice=voice)
            (made if len(sound.samples) else failed).append(name)
        except Exception:
            log.exception("The %s voice failed", name)
            failed.append(name)
    detail = f"Working: {', '.join(made) or 'none'}" + (f". Failed: {', '.join(failed)}" if failed else "")
    return Check("Voices", Status.WARN if failed else Status.OK, detail)
