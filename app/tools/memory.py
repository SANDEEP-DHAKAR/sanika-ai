"""Remember and forget."""

from typing import Literal

from pydantic import Field

from app.database.local import LocalDatabase
from app.memory.store import CATEGORIES, MemoryStore, check, is_sensitive
from app.services.preferences import MemoryPreferences
from app.tools.base import Args, Plan, Question, Tool, Turn


class RememberArgs(Args):
    kind: Literal["preference", "instruction", "fact", "project", "application", "summary"]
    text: str = Field(description="One short sentence")


class ForgetArgs(Args):
    id: str = Field(description="The 6-letter id shown in the memory list")


class MemoryTools:
    def __init__(self, db: LocalDatabase, store: MemoryStore) -> None:
        self._db, self._store = db, store

    def tools(self) -> list[Tool]:
        if not MemoryPreferences.load(self._db).enabled:
            return []
        return [
            Tool("remember", "Save something lasting about the user, when they ask for it or "
                 "clearly state a lasting preference. Never passwords, codes or ID numbers.",
                 RememberArgs, self._remember, "Remembering"),
            Tool("forget", "Delete one saved memory.", ForgetArgs, self._forget, "Forgetting"),
        ]

    def _remember(self, args: RememberArgs, turn: Turn) -> Plan:
        text = check(args.text)
        ask = MemoryPreferences.load(self._db).ask_first or turn.outside_text or is_sensitive(text)
        return Plan(
            run=lambda _stop: f"Saved with id {self._store.add(args.kind, text)[:6]}.",
            question=Question("Remember this?", f"{CATEGORIES[args.kind]}\n\n{text}", "Remember")
            if ask else None,
            summary=CATEGORIES[args.kind])

    def _forget(self, args: ForgetArgs, _turn: Turn) -> Plan:
        memory = self._store.find(args.id)

        def run(_stop) -> str:
            self._store.delete(memory.id)
            return "Forgotten."
        return Plan(run, Question("Forget this?", memory.text, "Forget"),
                    CATEGORIES[memory.category])
