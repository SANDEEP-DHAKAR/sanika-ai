"""Conversations as the app works with them. Storage is in app/database/history.py."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum

MAX_MESSAGE_CHARS = 20_000
MAX_TITLE_CHARS = 100
DEFAULT_TITLE = "New chat"


class Role(Enum):
    USER = "user"
    ASSISTANT = "assistant"
    NOTICE = "notice"  # from the app itself: never sent to the AI and never stored


def _new_id() -> str:
    return uuid.uuid4().hex


def clean_title(text: str, limit: int = MAX_TITLE_CHARS) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"


@dataclass
class Message:
    role: Role
    text: str
    can_retry: bool = False
    at: datetime = field(default_factory=datetime.now)
    id: str = field(default_factory=_new_id)
    status: str = ""  # what Sanika is doing right now; never stored


@dataclass
class Conversation:
    id: str = field(default_factory=_new_id)
    title: str = DEFAULT_TITLE
    messages: list[Message] = field(default_factory=list)
    last_at: datetime = field(default_factory=datetime.now)
    loaded: bool = True  # False while only the title has been read from disk

    @property
    def is_empty(self) -> bool:
        return self.loaded and not self.messages

    def add(self, role: Role, text: str, can_retry: bool = False) -> Message:
        message = Message(role, text, can_retry)
        if self.messages:  # keeps the order exact, even within one millisecond
            message.at = max(message.at, self.messages[-1].at + timedelta(milliseconds=1))
        self.messages.append(message)
        if role is Role.USER:
            self.last_at = message.at
            if self.title == DEFAULT_TITLE:
                self.title = clean_title(text, 40)
        return message


class ConversationList:
    """Most recently used first. There is always a current conversation."""

    def __init__(self) -> None:
        self.items = [Conversation()]
        self.current = self.items[0]

    def find(self, conversation_id: str) -> Conversation | None:
        return next((c for c in self.items if c.id == conversation_id), None)

    def new(self) -> Conversation:
        """Reuse an empty chat, so they do not pile up."""
        empty = next((c for c in self.items if c.is_empty), None)
        if empty is None:
            empty = Conversation()
            self.items.insert(0, empty)
        self.current = empty
        return empty

    def sort(self) -> None:
        self.items.sort(key=lambda c: (c.is_empty, c.last_at), reverse=True)

    def merge(self, stored: list[Conversation]) -> None:
        """Add chats read from disk. Ones already open keep their messages."""
        for conversation in stored:
            known = self.find(conversation.id)
            if known is None:
                self.items.append(conversation)
            elif not known.loaded:
                known.title, known.last_at = conversation.title, conversation.last_at
        self.sort()

    def remove(self, conversation_id: str) -> None:
        self.items = [c for c in self.items if c.id != conversation_id]
        if self.current.id == conversation_id:
            self.new()
