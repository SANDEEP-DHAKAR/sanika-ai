"""Copies local changes to TiDB Cloud in the background.

First sync with a cloud database: download what is there, then upload local data.
Every later sync: upload only the rows marked dirty.
This is designed for one PC. Live sync between several PCs is not supported.
"""

import logging
import threading
import time
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import Connection, Engine, Table, insert, select, update
from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import CloudUnavailable
from app.database.cloud import CLOUD_TABLES, explain
from app.database.local import LocalDatabase
from app.database.models import CHAT_MODELS, SYNCED_MODELS, ActionLogEntry
from app.services.preferences import SyncPreferences

log = logging.getLogger(__name__)

BATCH = 200
TARGET_KEY = "cloud_target."  # plus the table name


class Cloud(Protocol):
    target: str

    def connect(self) -> Engine: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class SyncResult:
    ok: bool
    message: str
    uploaded: int = 0
    downloaded: int = 0


class SyncService:
    def __init__(self, local: LocalDatabase, cloud: Cloud | None = None) -> None:
        self._local = local
        self._cloud = cloud
        self._off_reason = "Cloud sync is off."
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self._cloud is not None

    def sync(self) -> SyncResult:
        """Never raises for cloud trouble. Unsent rows stay queued."""
        if not self._lock.acquire(blocking=False):
            return SyncResult(False, "A sync is already running.")
        try:
            if self._cloud is None:
                return SyncResult(False, self._off_reason)
            started = time.monotonic()
            engine = self._cloud.connect()
            uploaded = downloaded = 0
            for model in SYNCED_MODELS:
                # Read each time: settings from another PC may just have been downloaded.
                if model in CHAT_MODELS and not SyncPreferences.load(self._local).chats:
                    continue
                key = TARGET_KEY + model.__tablename__
                if self._local.get_state(key) != self._cloud.target:
                    downloaded += self._first_sync(engine, model)
                    self._local.set_state(key, self._cloud.target)
                uploaded += self._upload(engine, model)
        except (CloudUnavailable, SQLAlchemyError) as exc:
            message = str(exc) if isinstance(exc, CloudUnavailable) else explain(exc)
            log.warning("Sync failed: %s", message)
            return SyncResult(False, f"{message} Your data is safe on this PC.")
        finally:
            self._lock.release()
        log.info("Sync finished: %d uploaded, %d downloaded, %.1f s", uploaded, downloaded,
                 time.monotonic() - started)
        return SyncResult(True, "Synced with TiDB Cloud.", uploaded, downloaded)

    def use_cloud(self, cloud: Cloud | None, off_reason: str = "") -> None:
        """Switch connection. Waits for a running sync to finish first."""
        with self._lock:
            if self._cloud is not None:
                self._cloud.close()
            self._cloud = cloud
            self._off_reason = off_reason or "Cloud sync is off."

    def close(self) -> None:
        if self._cloud is not None:
            self._cloud.close()

    def _first_sync(self, engine: Engine, model: type) -> int:
        count, last_id = 0, ""
        table = CLOUD_TABLES[model.__tablename__]
        # Everything local is queued: this cloud database has not seen it yet.
        with self._local.session() as s:
            s.execute(update(model).values(dirty=True))
        while True:
            with engine.connect() as conn:
                rows = conn.execute(
                    select(table).where(table.c.id > last_id).order_by(table.c.id).limit(BATCH)
                ).mappings().all()
            if not rows:
                return count
            with self._local.session() as s:
                for row in rows:
                    mine = s.get(model, row["id"])
                    if mine is None or row["updated_at"] > mine.updated_at:
                        s.merge(model(**row, dirty=False))
                        count += 1
            last_id = rows[-1]["id"]

    def _upload(self, engine: Engine, model: type) -> int:
        table = CLOUD_TABLES[model.__tablename__]
        total = 0
        while True:
            with self._local.session() as s:
                found = s.scalars(select(model).where(model.dirty.is_(True)).limit(BATCH))
                rows = [{c.name: getattr(r, c.name) for c in table.columns} for r in found]
            if not rows:
                return total
            if model is ActionLogEntry and not SyncPreferences.load(self._local).chats:
                for row in rows:  # file names, commands and searches are as private as chats
                    if row["action"].startswith("tool."):
                        row["detail"] = ""
            with engine.begin() as conn:
                self._upsert(conn, table, rows)
            with self._local.session() as s:
                for row in rows:
                    # If the row changed during the upload, it stays dirty.
                    s.execute(update(model).where(
                        model.id == row["id"], model.updated_at == row["updated_at"]
                    ).values(dirty=False))
            total += len(rows)
            if len(rows) < BATCH:
                return total

    @staticmethod
    def _upsert(conn: Connection, table: Table, rows: list[dict]) -> None:
        ids = [r["id"] for r in rows]
        existing = {row.id: row.updated_at for row in conn.execute(
            select(table.c.id, table.c.updated_at).where(table.c.id.in_(ids))
        )}
        new = [r for r in rows if r["id"] not in existing]
        if new:
            conn.execute(insert(table), new)
        for row in rows:
            if row["id"] in existing and row["updated_at"] > existing[row["id"]]:
                conn.execute(update(table).where(table.c.id == row["id"]).values(**row))
