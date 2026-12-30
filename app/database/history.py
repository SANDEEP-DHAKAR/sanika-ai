"""Stores conversations in the local database."""

from datetime import datetime

from sqlalchemy import func, or_, select, update

from app.core.conversation import Conversation, Message, Role
from app.database.local import LocalDatabase
from app.database.models import ConversationRow, MessageRow, now_ms


def _to_ms(value: datetime) -> int:
    return round(value.timestamp() * 1000)


def _from_ms(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000)


class HistoryStore:
    def __init__(self, db: LocalDatabase) -> None:
        self._db = db

    def conversations(self) -> list[Conversation]:
        """Titles only. Messages are read when a chat is opened."""
        with self._db.session() as s:
            rows = s.scalars(select(ConversationRow).where(ConversationRow.deleted.is_(False))
                             .order_by(ConversationRow.last_at.desc()))
            return [Conversation(id=r.id, title=r.title, last_at=_from_ms(r.last_at), loaded=False)
                    for r in rows]

    def messages(self, conversation_id: str) -> list[Message]:
        with self._db.session() as s:
            rows = s.scalars(
                select(MessageRow)
                .where(MessageRow.conversation_id == conversation_id, MessageRow.deleted.is_(False))
                .order_by(MessageRow.created_at, MessageRow.id))
            return [Message(Role(r.role), r.text, at=_from_ms(r.created_at), id=r.id) for r in rows]

    def save_message(self, conversation_id: str, title: str, last_at: datetime,
                     message: Message) -> None:
        """Save a message and its chat together, so neither can exist alone."""
        now = now_ms()
        with self._db.session() as s:
            chat = s.get(ConversationRow, conversation_id)
            if chat is None:
                s.add(ConversationRow(id=conversation_id, title=title, last_at=_to_ms(last_at),
                                      updated_at=now, deleted=False, dirty=True))
            elif chat.deleted:
                return  # deleted while the reply was still arriving
            else:
                chat.last_at = _to_ms(last_at)
                chat.updated_at = max(now, chat.updated_at + 1)
                chat.dirty = True
            s.add(MessageRow(
                id=message.id, conversation_id=conversation_id, role=message.role.value,
                text=message.text, created_at=_to_ms(message.at),
                updated_at=now, deleted=False, dirty=True))

    def rename(self, conversation_id: str, title: str) -> None:
        with self._db.session() as s:
            s.execute(update(ConversationRow).where(ConversationRow.id == conversation_id)
                      .values(title=title, **_changed(ConversationRow)))

    def delete_messages(self, ids: list[str]) -> None:
        with self._db.session() as s:
            s.execute(update(MessageRow).where(MessageRow.id.in_(ids))
                      .values(text="", deleted=True, **_changed(MessageRow)))

    def delete(self, conversation_id: str) -> None:
        """Erase the text. An empty marker stays, so that a sync can delete the cloud copy."""
        with self._db.session() as s:
            s.execute(update(ConversationRow).where(ConversationRow.id == conversation_id)
                      .values(title="", deleted=True, **_changed(ConversationRow)))
            s.execute(update(MessageRow).where(MessageRow.conversation_id == conversation_id)
                      .values(text="", deleted=True, **_changed(MessageRow)))
        self._db.log_action("chat.delete", "ok")

    def search(self, words: str) -> set[str]:
        """Ids of chats where every word appears in the title or in one of the messages."""
        found: set[str] | None = None
        with self._db.session() as s:
            for word in words.split():
                hits = set(s.scalars(
                    select(ConversationRow.id)
                    .outerjoin(MessageRow, MessageRow.conversation_id == ConversationRow.id)
                    .where(ConversationRow.deleted.is_(False),
                           or_(ConversationRow.title.icontains(word, autoescape=True),
                               MessageRow.text.icontains(word, autoescape=True)))
                    .distinct()))
                found = hits if found is None else found & hits
        return found or set()


def _changed(model: type) -> dict:
    """Mark for upload. The time always moves forward, so the newest change wins."""
    # With two arguments, SQLite's max() returns the larger one.
    return {"updated_at": func.max(model.updated_at + 1, now_ms()), "dirty": True}
