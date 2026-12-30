"""Keeps memories in the local database and picks the useful ones for a question."""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select

from app.core.errors import SanikaError
from app.database.local import LocalDatabase
from app.database.models import MemoryRow, now_ms
from app.security.redaction import redact

CATEGORIES = {
    "preference": "Preferences", "instruction": "Instructions", "fact": "Important facts",
    "project": "Projects", "application": "Applications", "summary": "Summaries",
}
MAX_TEXT = 500
MAX_ITEMS = 500
ALWAYS_USED = ("instruction", "preference")

_WORD = re.compile(r"[\w\u0900-\u097f]{3,}")
# Numbers that must never be stored: cards, Aadhaar, PAN, one-time codes and passwords.
_PRIVATE = [
    re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)"),
    re.compile(r"(?<!\d)\d{4}[ -]?\d{4}[ -]?\d{4}(?!\d)"),
    re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
    re.compile(r"(?i)(?:\b(?:password|passcode|passwd|pin(?!\s*code)|otp|cvv)\b|पासवर्ड|पिन |ओटीपी).{0,20}?\d"),
    re.compile(r"(?i)(?:\b(?:password|passcode|passwd)\b|पासवर्ड)\s*(?:is|hai|है|=|:)"),
]
# Allowed, but only after asking, even if asking is turned off.
_SENSITIVE = re.compile(
    r"(?i)\b(?:health|disease|illness|medicine|doctor|diagnos\w*|bimar\w*|dawai|religion|caste|"
    r"salary|income|loan|bank|account|address|phone|mobile|birthday|aadhaar|aadhar|passport)\b"
    r"|\d{10}|[\w.+-]+@[\w-]+\.\w+|बीमारी|दवाई|धर्म|जाति|वेतन|बैंक|पता")


class MemoryProblem(SanikaError):
    """This cannot be remembered. The message says why."""


@dataclass(frozen=True)
class Memory:
    id: str
    category: str
    text: str
    at: datetime


def check(text: str) -> str:
    text = " ".join(text.split())
    if not text:
        raise MemoryProblem("There is nothing to remember.")
    if len(text) > MAX_TEXT:
        raise MemoryProblem(f"A memory can have at most {MAX_TEXT} characters.")
    if redact(text) != text or any(p.search(text) for p in _PRIVATE):
        raise MemoryProblem("Sanika never stores passwords, codes, keys, card or ID numbers.")
    return text


def is_sensitive(text: str) -> bool:
    return bool(_SENSITIVE.search(text))


class MemoryStore:
    def __init__(self, db: LocalDatabase) -> None:
        self._db = db

    def all(self) -> list[Memory]:
        with self._db.session() as s:
            rows = s.scalars(select(MemoryRow).where(MemoryRow.deleted.is_(False))
                             .order_by(MemoryRow.created_at.desc()))
            return [Memory(r.id, r.category, r.text, datetime.fromtimestamp(r.created_at / 1000))
                    for r in rows]

    def add(self, category: str, text: str) -> str:
        text = check(text)
        if category not in CATEGORIES:
            raise MemoryProblem("Unknown kind of memory.")
        with self._db.session() as s:
            known = select(MemoryRow).where(MemoryRow.deleted.is_(False))
            for row in s.scalars(known.where(MemoryRow.category == category)):
                if row.text.casefold() == text.casefold():
                    return row.id
            if s.scalar(select(func.count()).select_from(known.subquery())) >= MAX_ITEMS:
                raise MemoryProblem("The memory is full. Delete something in the Memory screen.")
            now = now_ms()
            row = MemoryRow(id=uuid.uuid4().hex, category=category, text=text, created_at=now,
                            updated_at=now, deleted=False, dirty=True)
            s.add(row)
        # The log says that something was saved, not what.
        self._db.log_action("memory.save", "ok", CATEGORIES[category])
        return row.id

    def update(self, memory_id: str, category: str, text: str) -> None:
        self._change(memory_id, category=category, text=check(text))
        self._db.log_action("memory.edit", "ok")

    def delete(self, memory_id: str) -> None:
        """Erases the text. The empty marker lets a sync delete the cloud copy."""
        self._change(memory_id, text="", deleted=True)
        self._db.log_action("memory.delete", "ok")

    def _change(self, memory_id: str, **values: object) -> None:
        with self._db.session() as s:
            row = s.get(MemoryRow, memory_id)
            if row is None or row.deleted:
                raise MemoryProblem("That memory no longer exists.")
            for name, value in values.items():
                setattr(row, name, value)
            row.updated_at = max(now_ms(), row.updated_at + 1)
            row.dirty = True

    def find(self, short_id: str) -> Memory:
        found = [m for m in self.all() if len(short_id) >= 6 and m.id.startswith(short_id)]
        if len(found) != 1:
            raise MemoryProblem("That memory was not found.")
        return found[0]

    def relevant(self, question: str, max_chars: int) -> list[Memory]:
        """Rules and preferences first, then what shares words with the question, then the newest."""
        words = {w.casefold() for w in _WORD.findall(question)}

        def rank(memory: Memory) -> tuple[bool, int]:
            shared = len(words & {w.casefold() for w in _WORD.findall(memory.text)})
            return memory.category in ALWAYS_USED, shared

        chosen: list[Memory] = []
        size = 0
        for memory in sorted(self.all(), key=rank, reverse=True):  # keeps newest first in a tie
            if size + len(memory.text) <= max_chars:
                chosen.append(memory)
                size += len(memory.text)
        return chosen
