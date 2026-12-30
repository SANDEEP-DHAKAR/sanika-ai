"""Entry point.

  python -m app.main                             open the app
  python -m app.main --check                     print the self-check
  python -m app.main --sync                      sync with TiDB Cloud now
  python -m app.main --set-secret NAME           store a password or key
  python -m app.main --delete-secret NAME        remove it
"""

import argparse
import getpass
import logging
import sys
from pathlib import Path

from app import __version__
from app.config.settings import Settings, load_settings
from app.core import identity
from app.core.context import AppContext
from app.core.errors import SanikaError, StartupError
from app.security.secrets import KNOWN_SECRETS, SecretStore
from app.services.health import Status, check_voice, run_checks
from app.utils.logging_setup import close_logging, install_exception_hooks, setup_logging

log = logging.getLogger(__name__)
ICON = Path(__file__).parent / "ui" / "styles" / "sanika.ico"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="sanika", description=identity.MOTTO)
    parser.add_argument("--version", action="version", version=__version__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="print the self-check")
    group.add_argument("--sync", action="store_true", help="sync with TiDB Cloud now")
    group.add_argument("--set-secret", choices=KNOWN_SECRETS, metavar="NAME",
                       help="store a secret: " + ", ".join(KNOWN_SECRETS))
    group.add_argument("--delete-secret", choices=KNOWN_SECRETS, metavar="NAME",
                       help="remove a stored secret")
    return parser.parse_args(argv)


def set_secret(name: str) -> int:
    print("Paste the value and press Enter. Nothing will appear while you type.")
    SecretStore().set(name, getpass.getpass(f"{name}: "))
    print(f"{name} saved in Windows Credential Manager.")
    return 0


def delete_secret(name: str) -> int:
    print(f"{name} removed." if SecretStore().delete(name) else f"{name} was not stored.")
    return 0


def run_check(ctx: AppContext) -> int:
    checks = [*run_checks(ctx), check_voice(ctx)]
    report = "\n".join(f"[{c.status.value:<4}] {c.name:<18} {c.detail}" for c in checks)
    (ctx.paths.logs / "check.txt").write_text(report + "\n", encoding="utf-8")  # the .exe has no console
    print(report)
    return 1 if any(c.status is Status.FAIL for c in checks) else 0


def run_sync(ctx: AppContext) -> int:
    result = ctx.sync.sync()
    print(result.message)
    if result.ok:
        print(f"Uploaded: {result.uploaded}, downloaded: {result.downloaded}")
    return 0 if result.ok else 1


def run_window(settings: Settings) -> int:
    # Imported here so that --check and --sync do not load Qt.
    from PySide6.QtCore import QLockFile
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from app.utils.windows_shell import set_app_id, show_window_of

    set_app_id()
    qt = QApplication.instance() or QApplication(sys.argv[:1])
    qt.setApplicationName(identity.NAME)
    qt.setWindowIcon(QIcon(str(ICON)))

    lock = QLockFile(str(settings.paths.lock_file))
    lock.setStaleLockTime(0)  # only a lock left by a dead process is ignored
    if not lock.tryLock(100):
        # Opening Sanika again shows the window that is already there.
        process_id = lock.getLockInfo()[0]
        if not show_window_of(process_id, identity.NAME):
            QMessageBox.information(None, identity.NAME, "Sanika is already starting or running.")
        return 0

    from app.ui.main_window import MainWindow
    from app.ui.theme import apply_theme

    apply_theme(qt)

    ctx = None
    try:
        ctx = AppContext(settings)
        ctx.db.log_action("app.start", "ok", __version__)
        window = MainWindow(ctx)
        window.show()
        code = qt.exec()
        window.tasks.stop()
        ctx.db.log_action("app.stop", "ok")
        return code
    except StartupError as exc:
        log.error("Startup failed: %s", exc)
        QMessageBox.critical(None, identity.NAME, str(exc))
        return 1
    finally:
        if ctx is not None:
            ctx.close()
        lock.unlock()


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    try:
        if args.set_secret:
            return set_secret(args.set_secret)
        if args.delete_secret:
            return delete_secret(args.delete_secret)

        settings = load_settings()
        settings.paths.create()
        command_line = args.check or args.sync
        setup_logging(settings.paths.logs, settings.log_level, console=not command_line)
        install_exception_hooks()

        if command_line:
            ctx = AppContext(settings)
            try:
                return run_check(ctx) if args.check else run_sync(ctx)
            finally:
                ctx.close()
        return run_window(settings)
    except SanikaError as exc:
        if sys.stderr is not None:
            print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        close_logging()


if __name__ == "__main__":
    sys.exit(main())
