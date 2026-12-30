"""Upgrades the local database one step at a time.

SQLite stores the current version in "PRAGMA user_version".
Never edit a released migration. Add a new one at the end of the list.
"""

import logging
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from app.core.errors import StartupError

log = logging.getLogger(__name__)

_SYNC_COLUMNS = """
    id VARCHAR(64) NOT NULL PRIMARY KEY,
    updated_at BIGINT NOT NULL,
    deleted BOOLEAN NOT NULL,
    dirty BOOLEAN NOT NULL,
"""

MIGRATIONS: list[tuple[str, ...]] = [
    # 1: foundation
    (
        f"CREATE TABLE settings ({_SYNC_COLUMNS} value TEXT NOT NULL)",
        "CREATE INDEX ix_settings_updated_at ON settings (updated_at)",
        f"CREATE TABLE action_log ({_SYNC_COLUMNS} action VARCHAR(80) NOT NULL,"
        " status VARCHAR(20) NOT NULL, detail TEXT NOT NULL)",
        "CREATE INDEX ix_action_log_updated_at ON action_log (updated_at)",
        "CREATE TABLE local_state (key VARCHAR(64) NOT NULL PRIMARY KEY, value TEXT NOT NULL)",
    ),
    # 2: conversation history
    (
        f"CREATE TABLE conversations ({_SYNC_COLUMNS} title VARCHAR(200) NOT NULL,"
        " last_at BIGINT NOT NULL)",
        "CREATE INDEX ix_conversations_updated_at ON conversations (updated_at)",
        f"CREATE TABLE messages ({_SYNC_COLUMNS} conversation_id VARCHAR(64) NOT NULL,"
        " role VARCHAR(20) NOT NULL, text TEXT NOT NULL, created_at BIGINT NOT NULL)",
        "CREATE INDEX ix_messages_updated_at ON messages (updated_at)",
        "CREATE INDEX ix_messages_conversation_id ON messages (conversation_id)",
    ),
    # 3: memory
    (
        f"CREATE TABLE memories ({_SYNC_COLUMNS} category VARCHAR(20) NOT NULL,"
        " text TEXT NOT NULL, created_at BIGINT NOT NULL)",
        "CREATE INDEX ix_memories_updated_at ON memories (updated_at)",
    ),
]


def migrate(db_file: Path, before_upgrade: Callable[[], object] | None = None) -> int:
    """Bring the file up to date and return its version."""
    target = len(MIGRATIONS)
    # isolation_level=None gives full control, so each step is all-or-nothing.
    with closing(sqlite3.connect(db_file, isolation_level=None, timeout=5)) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > target:
            raise StartupError(
                "The database was created by a newer version of SANIKA AI. Update the app."
            )
        if 0 < version < target and before_upgrade:
            before_upgrade()
        for number in range(version + 1, target + 1):
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Another copy of the app may have done this step while we waited.
                if conn.execute("PRAGMA user_version").fetchone()[0] >= number:
                    conn.execute("COMMIT")
                    continue
                for statement in MIGRATIONS[number - 1]:
                    conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {number}")
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            log.info("Database upgraded to version %d", number)
    return target
