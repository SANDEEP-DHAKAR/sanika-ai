"""Local tables.

Synced tables share four columns:
  id          stable key, the same locally and in TiDB
  updated_at  UTC time in milliseconds; the newer version wins
  deleted     a delete is synced as a flag, so it reaches the cloud too
  dirty       local only: this row still has to be uploaded
"""

import time

from sqlalchemy import BigInteger, Boolean, String, Text
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now_ms() -> int:
    return time.time_ns() // 1_000_000


class Base(DeclarativeBase):
    pass


class SyncedRow:
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    updated_at: Mapped[int] = mapped_column(BigInteger, index=True)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    dirty: Mapped[bool] = mapped_column(Boolean, default=True)


class Setting(SyncedRow, Base):
    __tablename__ = "settings"

    value: Mapped[str] = mapped_column(Text)  # JSON


class ActionLogEntry(SyncedRow, Base):
    __tablename__ = "action_log"

    action: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20))
    detail: Mapped[str] = mapped_column(Text, default="")


class ConversationRow(SyncedRow, Base):
    __tablename__ = "conversations"

    title: Mapped[str] = mapped_column(String(200))
    last_at: Mapped[int] = mapped_column(BigInteger)  # last question, used for sorting


class MessageRow(SyncedRow, Base):
    __tablename__ = "messages"

    conversation_id: Mapped[str] = mapped_column(String(64), index=True)
    role: Mapped[str] = mapped_column(String(20))
    # MySQL's plain TEXT stops at 64 KB, which a long reply can exceed.
    text: Mapped[str] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))
    created_at: Mapped[int] = mapped_column(BigInteger)


class MemoryRow(SyncedRow, Base):
    __tablename__ = "memories"

    category: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(BigInteger)


class LocalState(Base):
    """Bookkeeping for this PC. Never uploaded."""

    __tablename__ = "local_state"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


# Private, so synced only if allowed.
CHAT_MODELS: tuple[type, ...] = (ConversationRow, MessageRow, MemoryRow)
SYNCED_MODELS: tuple[type, ...] = (Setting, ActionLogEntry, *CHAT_MODELS)
