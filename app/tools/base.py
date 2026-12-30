"""The shape of a tool.

A tool never acts straight away. It returns a Plan: what will happen, and the question to put
to the user first. Only the toolbox carries plans out, so no tool can skip the question.
"""

import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum

from pydantic import BaseModel, ConfigDict

from app.core.errors import SanikaError


class ToolError(SanikaError):
    """The tool could not do it. The AI gets the message and can explain or try another way."""


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Answer(Enum):
    NO = "no"
    ONCE = "once"
    ALWAYS = "always"


@dataclass(frozen=True)
class Question:
    """Shown to the user before anything happens."""

    title: str
    detail: str  # exactly what will happen: full path, command, address or change
    button: str = "Allow"
    warning: str = ""
    always: str = ""  # text of the "always allow" button, empty if that is not offered


@dataclass(frozen=True)
class Plan:
    # Gets an event that is set when the user presses Stop. Runs on a worker thread.
    run: Callable[[threading.Event], str]
    question: Question | None  # None only for harmless reading
    summary: str = ""  # for the action log
    allowed: bool = False  # the user chose "always" for this earlier
    allow_always: Callable[[], None] | None = None


@dataclass
class Turn:
    """One question from the user, from asking until the reply is complete."""

    ask: Callable[[Question], Awaitable[Answer]]
    status: Callable[[str], None] = lambda _text: None
    user_text: str = ""
    spoken: bool = False
    sources: dict[str, str] = field(default_factory=dict)  # address: title
    # Set after reading a web page or file. Such text may contain hidden orders to the AI,
    # so from then on "always allow" does not count and every action is asked again.
    outside_text: bool = False
    looked_up: bool = False  # the web was asked; without sources, nothing was found
    acted: bool = False  # something the user allowed has been done


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[Args]
    plan: Callable[[Args, Turn], Plan]  # runs on a worker thread
    status: str
    reads_outside_text: bool = False

    def schema(self) -> dict:
        full = self.args.model_json_schema()
        properties = {
            name: {k: v for k, v in rules.items() if k in ("type", "enum", "description")}
            for name, rules in full.get("properties", {}).items()}
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": properties,
                           "required": full.get("required", [])}}}
