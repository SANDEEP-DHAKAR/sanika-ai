"""Sync logic, with a second SQLite file standing in for TiDB."""

import contextlib
import socket
import threading

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, select
from sqlalchemy.dialects import mysql
from sqlalchemy.exc import OperationalError
from sqlalchemy.schema import CreateTable

from app.config.settings import Settings
from app.core.context import AppContext
from app.core.errors import CloudUnavailable
from app.database.cloud import CLOUD_METADATA, CLOUD_TABLES, CloudDatabase, explain
from app.database.models import ActionLogEntry, Setting
from app.security.secrets import TIDB_PASSWORD, SecretStore
from app.services import sync as sync_module
from app.services.sync import SyncService


class FakeCloud:
    def __init__(self, file, target="cloud-1"):
        self.target = target
        self.online = True
        self.engine = create_engine(f"sqlite:///{file}")
        CLOUD_METADATA.create_all(self.engine)

    def connect(self):
        if not self.online:
            raise CloudUnavailable("Offline.")
        return self.engine

    def close(self):
        self.engine.dispose()

    def rows(self, name="settings"):
        with self.engine.connect() as c:
            return {r["id"]: r for r in c.execute(select(CLOUD_TABLES[name])).mappings()}


@pytest.fixture
def cloud(tmp_path):
    c = FakeCloud(tmp_path / "cloud.db")
    yield c
    c.close()


def dirty(db, model=Setting):
    with db.session() as s:
        return len(list(s.scalars(select(model).where(model.dirty.is_(True)))))


def test_upload_update_delete(ctx, cloud):
    service = SyncService(ctx.db, cloud)
    ctx.db.set_setting("lang", "hi")
    assert service.sync().uploaded == 1
    assert service.sync().uploaded == 0
    ctx.db.set_setting("lang", "en")
    service.sync()
    assert cloud.rows()["lang"]["value"] == '"en"'
    ctx.db.delete_setting("lang")
    service.sync()
    assert cloud.rows()["lang"]["deleted"]


def test_offline_changes_wait_and_are_sent_later(ctx, cloud):
    service = SyncService(ctx.db, cloud)
    cloud.online = False
    ctx.db.set_setting("a", 1)
    result = service.sync()
    assert not result.ok and "safe on this PC" in result.message
    assert ctx.db.get_setting("a") == 1 and dirty(ctx.db) == 1
    cloud.online = True
    assert service.sync().uploaded == 1 and dirty(ctx.db) == 0


def test_new_pc_downloads_cloud_data(ctx, cloud, tmp_path):
    ctx.db.set_setting("lang", "hi")
    ctx.db.log_action("x", "ok")
    SyncService(ctx.db, cloud).sync()
    other_settings = Settings(data_dir=tmp_path / "pc2")
    other_settings.paths.create()
    other = AppContext(other_settings)
    result = SyncService(other.db, cloud).sync()
    assert (result.downloaded, result.uploaded) == (2, 0)
    assert other.db.get_setting("lang") == "hi"
    other.close()


def test_first_sync_keeps_the_newer_version(ctx, cloud):
    ctx.db.set_setting("lang", "local")
    with cloud.engine.begin() as c:
        c.execute(CLOUD_TABLES["settings"].insert(), [
            {"id": "lang", "value": '"old"', "updated_at": 1, "deleted": False}])
    SyncService(ctx.db, cloud).sync()
    assert ctx.db.get_setting("lang") == "local"
    assert cloud.rows()["lang"]["value"] == '"local"'


def test_switching_cloud_uploads_everything_again(ctx, cloud, tmp_path):
    ctx.db.set_setting("a", 1)
    SyncService(ctx.db, cloud).sync()
    second = FakeCloud(tmp_path / "cloud2.db", "cloud-2")
    SyncService(ctx.db, second).sync()
    assert "a" in second.rows()
    second.close()


def test_more_rows_than_one_batch(ctx, cloud, monkeypatch):
    monkeypatch.setattr(sync_module, "BATCH", 3)
    for i in range(8):
        ctx.db.log_action(f"a{i}", "ok")
    assert SyncService(ctx.db, cloud).sync().uploaded == 8
    assert len(cloud.rows("action_log")) == 8 and dirty(ctx.db, ActionLogEntry) == 0


def test_edit_during_upload_stays_queued(ctx, cloud, monkeypatch):
    service = SyncService(ctx.db, cloud)
    ctx.db.set_setting("a", 1)
    original = SyncService._upsert

    def upsert_then_edit(conn, table, rows):
        original(conn, table, rows)
        ctx.db.set_setting("a", 2)

    monkeypatch.setattr(SyncService, "_upsert", staticmethod(upsert_then_edit))
    service.sync()
    assert dirty(ctx.db) == 1
    monkeypatch.setattr(SyncService, "_upsert", staticmethod(original))
    service.sync()
    assert cloud.rows()["a"]["value"] == "2"


def test_context_explains_why_sync_is_off(tmp_path):
    s = Settings(data_dir=tmp_path, tidb_host="h", tidb_user="u")
    s.paths.create()
    c = AppContext(s)
    assert "TiDB password" in c.sync.sync().message
    SecretStore().set(TIDB_PASSWORD, "pw")
    c.reload_sync()  # no restart needed
    assert c.sync.enabled
    c.close()


def test_cloud_tables_are_valid_mysql_without_local_column():
    for table in CLOUD_TABLES.values():
        ddl = str(CreateTable(table).compile(dialect=mysql.dialect()))
        assert "dirty" not in ddl and "VARCHAR(64)" in ddl


def test_unreachable_server_is_handled():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    settings = Settings(tidb_host="127.0.0.1", tidb_port=port, tidb_user="u")
    with pytest.raises(CloudUnavailable, match="could not be reached"):
        CloudDatabase(settings, SecretStr("pw")).connect()


def test_server_without_encryption_is_refused():
    """A minimal MySQL server that offers no TLS and accepts any login."""
    listener = socket.create_server(("127.0.0.1", 0))

    def packet(seq, body):
        return len(body).to_bytes(3, "little") + bytes([seq]) + body

    def serve():
        conn, _ = listener.accept()
        # The client hanging up on us is the expected outcome.
        with conn, contextlib.suppress(ConnectionError):
            caps = 0x00080000 | 0x8000 | 0x0200 | 0x0008  # plugin auth, 4.1, no TLS
            conn.sendall(packet(0, b"\x0a8.0.11-fake\x00" + (1).to_bytes(4, "little")
                + b"12345678\x00" + (caps & 0xFFFF).to_bytes(2, "little") + b"\x2d"
                + b"\x02\x00" + (caps >> 16).to_bytes(2, "little") + b"\x15" + b"\x00" * 10
                + b"123456789012\x00" + b"mysql_native_password\x00"))
            ok = b"\x00\x00\x00\x02\x00\x00\x00"
            conn.recv(4096)
            conn.sendall(packet(2, ok))
            while conn.recv(4096):
                conn.sendall(packet(1, ok))

    threading.Thread(target=serve, daemon=True).start()
    settings = Settings(tidb_host="127.0.0.1", tidb_port=listener.getsockname()[1], tidb_user="u")
    with pytest.raises(CloudUnavailable, match="secure connection"):
        CloudDatabase(settings, SecretStr("pw")).connect()
    listener.close()


def test_login_error_message_hides_details():
    error = OperationalError("x", {}, Exception(1045, "Access denied for user 'secret-user'"))
    assert explain(error) == "TiDB rejected the username or password."


def test_details_of_tools_stay_on_this_pc(ctx, cloud):
    ctx.db.log_action("tool.read_file", "ok", "D:/private/plan.txt")
    ctx.db.log_action("app.start", "ok", "1.0")
    SyncService(ctx.db, cloud).sync()
    assert {(r["action"], r["detail"]) for r in cloud.rows("action_log").values()} == {
        ("tool.read_file", ""), ("app.start", "1.0")}
    assert "D:/private/plan.txt" in [a.detail for a in ctx.db.recent_actions()]


class TripCounter:
    """CloudDatabase with the server replaced, to see which questions are asked."""

    def __init__(self, monkeypatch, tables, missing_database=False):
        self.created_database = self.created_tables = 0
        self.cloud = CloudDatabase(Settings(tidb_host="127.0.0.1", tidb_user="u"), SecretStr("pw"))

        def show(_engine):
            if missing_database:
                raise OperationalError("x", {}, Exception(1049, "Unknown database"))
            return tables
        monkeypatch.setattr(self.cloud, "_tables", show)
        monkeypatch.setattr(self.cloud, "_create_database", lambda _name: self._add("created_database"))
        monkeypatch.setattr(CLOUD_METADATA, "create_all", lambda _engine: self._add("created_tables"))

    def _add(self, name):
        setattr(self, name, getattr(self, name) + 1)


@pytest.mark.parametrize("tables,missing,expected", [
    (set(CLOUD_TABLES), False, (0, 0)),  # the usual case: nothing to create
    ({"settings"}, False, (0, 1)),  # a table is new in this version
    (set(), True, (1, 1)),  # first use
])
def test_connecting_creates_only_what_is_missing(monkeypatch, tables, missing, expected):
    trips = TripCounter(monkeypatch, tables, missing)
    engine = trips.cloud.connect()
    assert trips.cloud.connect() is engine
    assert (trips.created_database, trips.created_tables) == expected
    trips.cloud.close()


def test_wrong_password_is_not_taken_for_a_missing_database(monkeypatch):
    trips = TripCounter(monkeypatch, set())

    def refuse(_engine):
        raise OperationalError("x", {}, Exception(1045, "no"))
    monkeypatch.setattr(trips.cloud, "_tables", refuse)
    with pytest.raises(CloudUnavailable, match="rejected"):
        trips.cloud.connect()
    assert trips.created_database == 0
