"""Daily local backups using SQLite's own safe copy method."""

import logging
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)


def create_backup(db_file: Path, backup_dir: Path, keep: int) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    final = backup_dir / f"sanika-{stamp}.db"
    partial = final.with_suffix(".partial")
    try:
        with closing(sqlite3.connect(db_file)) as src, closing(sqlite3.connect(partial)) as dst:
            src.backup(dst)
            # A single self-contained file is easier to copy and restore.
            dst.execute("PRAGMA journal_mode = DELETE")
            result = dst.execute("PRAGMA quick_check").fetchone()[0]
        if result != "ok":
            raise sqlite3.DatabaseError(f"Backup failed its check: {result}")
        partial.replace(final)
    finally:
        partial.unlink(missing_ok=True)

    for old in list_backups(backup_dir)[keep:]:
        old.unlink(missing_ok=True)
    log.info("Backup created: %s", final.name)
    return final


def list_backups(backup_dir: Path) -> list[Path]:
    """Newest first. The timestamp in the name makes sorting by name correct."""
    return sorted(backup_dir.glob("sanika-*.db"), reverse=True)


def backup_if_due(db_file: Path, backup_dir: Path, keep: int) -> Path | None:
    """Back up at most once per calendar day."""
    today = datetime.now().strftime("sanika-%Y%m%d-")
    if any(b.name.startswith(today) for b in list_backups(backup_dir)):
        return None
    return create_backup(db_file, backup_dir, keep)
