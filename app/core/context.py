"""Creates the shared objects at startup and closes them at shutdown."""

import logging
import sqlite3
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from app import __version__
from app.ai.service import AIService
from app.config.settings import Settings
from app.core.errors import StartupError
from app.database.backup import backup_if_due, create_backup
from app.database.cloud import CloudDatabase
from app.database.history import HistoryStore
from app.database.local import LocalDatabase
from app.database.migrations import migrate
from app.security.secrets import TIDB_PASSWORD, SecretStore
from app.memory.store import MemoryStore
from app.services.preferences import PermissionPreferences
from app.services.sync import SyncService
from app.tools.base import Tool
from app.tools.commands import CommandTools
from app.tools.files import FileTools
from app.tools.memory import MemoryTools
from app.tools.pc import PcTools
from app.tools.places import Places
from app.tools.toolbox import Toolbox
from app.tools.web import WebTools
from app.voice.service import VoiceService

log = logging.getLogger(__name__)


class AppContext:
    def __init__(self, settings: Settings, secrets: SecretStore | None = None) -> None:
        self.settings = settings
        self.paths = settings.paths
        self.secrets = secrets or SecretStore()
        self.db = self._open_database()
        self.sync = SyncService(self.db)
        self.reload_sync()
        self.history = HistoryStore(self.db)
        self.ai = AIService(self.db, self.secrets)
        self.voice = VoiceService(self.paths.voices, self.ai)
        self.ai.reads_naturally = self.voice.reads_naturally
        self.memory = MemoryStore(self.db)
        self.pc = PcTools(self.db, Path.home() / "Pictures" / "Sanika")
        self._add_tools()
        self._closed = False
        log.info("SANIKA AI %s ready", __version__)

    def _add_tools(self) -> None:
        places = Places(self.db, private=(self.paths.data, self.paths.logs))
        files, commands = FileTools(places, self.paths.file_backups), CommandTools(places)
        memory, web = MemoryTools(self.db, self.memory), WebTools(self.secrets)

        def if_allowed(switch: str, group: Callable[[], list[Tool]]) -> Callable[[], list[Tool]]:
            return lambda: group() if getattr(PermissionPreferences.load(self.db), switch) else []
        self.ai.memory = self.memory
        self.ai.toolbox = Toolbox(self.db, [
            memory.tools, if_allowed("web", web.tools), if_allowed("actions", self.pc.tools),
            if_allowed("actions", files.tools), if_allowed("actions", commands.tools)])

    def _open_database(self) -> LocalDatabase:
        file, backups, keep = self.paths.database, self.paths.backups, self.settings.backup_keep
        try:
            migrate(file, before_upgrade=lambda: create_backup(file, backups, keep))
            db = LocalDatabase(file)
            healthy = db.quick_check()
        except (sqlite3.DatabaseError, SQLAlchemyError) as exc:
            log.exception("Database could not be opened")
            raise StartupError(
                f"The database could not be opened: {file}\n"
                f"If it is damaged, replace it with a file from {backups}"
            ) from exc
        # A damaged database must never push good backups out of the folder.
        if healthy:
            try:
                backup_if_due(file, backups, keep)
            except (OSError, sqlite3.Error):
                log.exception("Daily backup failed")
        return db

    def reload_sync(self) -> None:
        """Apply the current TiDB settings. Waits for a running sync, so not for the UI thread."""
        cloud, reason = None, ""
        if not self.settings.cloud_configured:
            reason = "Cloud sync is off (no TiDB host in .env)."
        elif (password := self.secrets.get(TIDB_PASSWORD)) is None:
            reason = "Add your TiDB password in AI settings to turn on cloud sync."
        else:
            cloud = CloudDatabase(self.settings, password)
        self.sync.use_cloud(cloud, reason)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.voice.close()
        self.ai.close()
        self.sync.close()
        self.db.close()
        log.info("SANIKA AI closed cleanly")
