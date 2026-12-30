"""Connection to TiDB Cloud, which speaks the MySQL protocol."""

import logging
import ssl

import certifi
from pydantic import SecretStr
from sqlalchemy import Column, Engine, MetaData, Table, create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import SQLAlchemyError

from app.config.settings import Settings
from app.core.errors import CloudUnavailable
from app.database.models import SYNCED_MODELS

log = logging.getLogger(__name__)
UNKNOWN_DATABASE = 1049


def _build_cloud_tables() -> tuple[MetaData, dict[str, Table]]:
    """Copy the synced tables, leaving out the local-only 'dirty' column."""
    metadata = MetaData()
    tables = {}
    for model in SYNCED_MODELS:
        source = model.__table__
        columns = [
            Column(c.name, c.type, primary_key=c.primary_key, nullable=c.nullable)
            for c in source.columns if c.name != "dirty"
        ]
        tables[source.name] = Table(source.name, metadata, *columns)
    return metadata, tables


CLOUD_METADATA, CLOUD_TABLES = _build_cloud_tables()


def make_tidb_engine(settings: Settings, password: SecretStr, database: str | None) -> Engine:
    return create_engine(
        URL.create(
            "mysql+pymysql",
            username=settings.tidb_user,
            password=password.get_secret_value(),
            host=settings.tidb_host,
            port=settings.tidb_port,
            database=database,
            query={"charset": "utf8mb4"},
        ),
        connect_args={
            # Checks both the certificate and the host name. PyMySQL refuses to
            # continue if the server offers no encryption (covered by a test).
            "ssl": ssl.create_default_context(cafile=certifi.where()),
            "connect_timeout": 6,
            "read_timeout": 10,
            "write_timeout": 10,
        },
        pool_size=1,
        max_overflow=1,
        pool_pre_ping=True,
        pool_recycle=240,
        hide_parameters=True,
    )


def error_code(exc: Exception) -> object:
    args = getattr(getattr(exc, "orig", None), "args", ())
    return args[0] if args else None


def explain(exc: Exception) -> str:
    """Turn a driver error into a short message without private details."""
    code = error_code(exc)
    if code == 1045:
        return "TiDB rejected the username or password."
    if code in (2003, 2006, 2013):
        return "TiDB could not be reached. Check the internet connection."
    if code == 2026:
        return "A secure connection to TiDB could not be made, so nothing was sent."
    return f"TiDB error ({code or type(exc).__name__})."


class CloudDatabase:
    """Creates the database and tables on first use, then hands out the engine."""

    def __init__(self, settings: Settings, password: SecretStr) -> None:
        self._settings = settings
        self._password = password
        self._engine: Engine | None = None
        self.target = f"{settings.tidb_host}/{settings.tidb_user}/{settings.tidb_database}"

    def connect(self) -> Engine:
        if self._engine is not None:
            return self._engine
        name = self._settings.tidb_database
        engine = make_tidb_engine(self._settings, self._password, name)
        try:
            # Usually everything exists. One question finds out, because each one takes
            # a trip to the server and back.
            try:
                tables = self._tables(engine)
            except SQLAlchemyError as exc:
                if error_code(exc) != UNKNOWN_DATABASE:
                    raise
                self._create_database(name)
                tables = set()
            if not tables >= set(CLOUD_TABLES):
                CLOUD_METADATA.create_all(engine)
        except SQLAlchemyError as exc:
            engine.dispose()
            raise CloudUnavailable(explain(exc)) from exc
        self._engine = engine
        return engine

    @staticmethod
    def _tables(engine: Engine) -> set[str]:
        with engine.connect() as conn:
            return {row[0] for row in conn.execute(text("SHOW TABLES"))}

    def _create_database(self, name: str) -> None:
        server = make_tidb_engine(self._settings, self._password, None)
        try:
            with server.begin() as conn:
                conn.execute(text(f"CREATE DATABASE IF NOT EXISTS `{name}`"))
        finally:
            server.dispose()

    def close(self) -> None:
        if self._engine is not None:
            self._engine.dispose()
            self._engine = None
