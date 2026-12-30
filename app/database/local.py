"""The local SQLite database. This is what the app always reads and writes."""

import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from app.database.models import ActionLogEntry, LocalState, Setting, now_ms
from app.security.redaction import redact


class LocalDatabase:
    def __init__(self, db_file: Path) -> None:
        self.engine = create_engine(
            URL.create("sqlite", database=str(db_file)), hide_parameters=True
        )
        event.listen(self.engine, "connect", self._configure)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @staticmethod
    def _configure(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA journal_mode = WAL")  # reads do not block writes
        cursor.execute("PRAGMA busy_timeout = 5000")
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Commit on success, roll back on any error."""
        with self._sessions.begin() as session:
            yield session

    def quick_check(self) -> bool:
        with self.engine.connect() as conn:
            return conn.execute(text("PRAGMA quick_check")).scalar() == "ok"

    def close(self) -> None:
        self.engine.dispose()

    # Settings

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.session() as s:
            row = s.get(Setting, key)
            return default if row is None or row.deleted else json.loads(row.value)

    def set_setting(self, key: str, value: Any) -> None:
        encoded = json.dumps(value, ensure_ascii=False)
        with self.session() as s:
            row = s.get(Setting, key)
            if row is None:
                s.add(Setting(id=key, value=encoded, updated_at=now_ms(),
                              deleted=False, dirty=True))
            else:
                row.value = encoded
                row.deleted = False
                self._touch(row)

    def delete_setting(self, key: str) -> None:
        with self.session() as s:
            row = s.get(Setting, key)
            if row is not None and not row.deleted:
                row.value = "null"
                row.deleted = True
                self._touch(row)

    @staticmethod
    def _touch(row: Setting) -> None:
        # Always moves forward, even for two edits in the same millisecond.
        row.updated_at = max(now_ms(), row.updated_at + 1)
        row.dirty = True

    # Action log

    def log_action(self, action: str, status: str, detail: str = "") -> None:
        with self.session() as s:
            s.add(ActionLogEntry(
                id=uuid.uuid4().hex, action=action, status=status, detail=redact(detail),
                updated_at=now_ms(), deleted=False, dirty=True,
            ))

    def recent_actions(self, limit: int = 100) -> list[ActionLogEntry]:
        with self.session() as s:
            query = (select(ActionLogEntry).where(ActionLogEntry.deleted.is_(False))
                     .order_by(ActionLogEntry.updated_at.desc()).limit(limit))
            return list(s.scalars(query))

    # State of this PC only

    def get_state(self, key: str) -> str | None:
        with self.session() as s:
            row = s.get(LocalState, key)
            return row.value if row else None

    def set_state(self, key: str, value: str) -> None:
        with self.session() as s:
            s.merge(LocalState(key=key, value=value))
