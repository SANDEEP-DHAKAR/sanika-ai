import sqlite3
from contextlib import closing

import pytest
from sqlalchemy import inspect

from app.core.context import AppContext
from app.core.errors import StartupError
from app.database import migrations
from app.database.backup import create_backup, list_backups
from app.database.models import Base


def test_migrated_tables_match_models(ctx):
    found = inspect(ctx.db.engine)
    assert set(found.get_table_names()) == set(Base.metadata.tables)
    for name, table in Base.metadata.tables.items():
        actual = {c["name"]: c["nullable"] for c in found.get_columns(name)}
        assert actual == {c.name: c.nullable for c in table.columns}


def test_failed_migration_changes_nothing(ctx, monkeypatch):
    broken = ("CREATE TABLE half (id INTEGER)", "NOT SQL")
    monkeypatch.setattr(migrations, "MIGRATIONS", [*migrations.MIGRATIONS, broken])
    called = []
    with pytest.raises(sqlite3.OperationalError):
        migrations.migrate(ctx.paths.database, before_upgrade=lambda: called.append(1))
    assert called == [1]
    with closing(sqlite3.connect(ctx.paths.database)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == len(migrations.MIGRATIONS) - 1
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='half'").fetchone()


def test_newer_database_is_refused(settings):
    with closing(sqlite3.connect(settings.paths.database)) as conn:
        conn.execute("PRAGMA user_version = 999")
    with pytest.raises(StartupError, match="newer version"):
        AppContext(settings)


def test_damaged_database_gives_clear_error(settings):
    settings.paths.database.write_bytes(b"this is not a database" * 500)
    with pytest.raises(StartupError, match="could not be opened"):
        AppContext(settings)


def test_settings_survive_restart(settings):
    first = AppContext(settings)
    first.db.set_setting("greeting", {"text": "नमस्ते Sandeep"})
    first.db.set_setting("temp", 1)
    first.db.delete_setting("temp")
    first.close()
    second = AppContext(settings)
    assert second.db.get_setting("greeting") == {"text": "नमस्ते Sandeep"}
    assert second.db.get_setting("temp", "gone") == "gone"
    second.close()


def test_action_log_is_redacted(ctx):
    ctx.db.log_action("test", "ok", "password=hunter2hunter2")
    assert "hunter2" not in ctx.db.recent_actions()[0].detail


def test_backup_restores_and_old_ones_are_removed(ctx):
    ctx.db.set_setting("a", 42)
    for _ in range(4):
        newest = create_backup(ctx.paths.database, ctx.paths.backups, keep=2)
    assert len(list_backups(ctx.paths.backups)) == 2
    with closing(sqlite3.connect(newest)) as conn:
        assert conn.execute("SELECT value FROM settings WHERE id='a'").fetchone()[0] == "42"


def test_daily_backup_runs_once(settings):
    for _ in range(2):
        AppContext(settings).close()
    assert len(list_backups(settings.paths.backups)) == 1
