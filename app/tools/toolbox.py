"""Runs tools for the AI: checks the input, asks the user, acts, and writes the action log."""

import asyncio
import json
import logging
import threading
from collections.abc import Callable

from pydantic import ValidationError

from app.core.errors import SanikaError
from app.database.local import LocalDatabase
from app.security.redaction import redact
from app.tools.base import Answer, Plan, Question, Tool, Turn

log = logging.getLogger(__name__)
MAX_RESULT = 5_000  # characters; a free AI plan cannot take much more
DENIED = "The user said no, so this was not done."  # the reply ends here, see AIService


class Toolbox:
    def __init__(self, db: LocalDatabase, groups: list[Callable[[], list[Tool]]]) -> None:
        self._db, self._groups = db, groups

    def available(self) -> list[Tool]:
        """Asked anew for every message, because settings may have changed."""
        return [tool for group in self._groups for tool in group()]

    async def call(self, name: str, arguments: str, turn: Turn) -> str:
        """Returns text for the AI. Problems are text too, so that the AI can explain them."""
        tool = next((t for t in self.available() if t.name == name), None)
        if tool is None:
            return "Error: this tool does not exist or is turned off."
        try:
            args = tool.args.model_validate(json.loads(arguments or "{}"))
        except (ValidationError, ValueError) as exc:
            detail = (f"{'.'.join(map(str, exc.errors()[0]['loc']))}: {exc.errors()[0]['msg']}"
                      if isinstance(exc, ValidationError) else "not valid JSON")
            return f"Error: wrong input, {detail}"
        turn.status(tool.status)
        stop = threading.Event()
        summary = ""
        try:
            plan = await asyncio.to_thread(tool.plan, args, turn)
            summary = plan.summary
            if not await self._permitted(plan, turn):
                self._log(name, "denied", summary)
                return DENIED
            turn.status(tool.status)
            result = await asyncio.to_thread(plan.run, stop)
        except asyncio.CancelledError:
            stop.set()
            self._log(name, "stopped", summary)
            raise
        except SanikaError as exc:
            self._log(name, "failed", f"{summary} {exc}".strip())
            return f"Error: {exc}"
        except Exception:
            log.exception("Tool %s failed", name)
            self._log(name, "failed", summary)
            return "Error: it failed unexpectedly. The details are in logs/sanika.log."
        self._log(name, "ok", summary)
        turn.acted = turn.acted or plan.question is not None
        result = redact(result)
        if len(result) > MAX_RESULT:
            result = result[:MAX_RESULT] + "\n[cut here because it is long]"
        if tool.reads_outside_text:
            turn.outside_text = True
            # The marks cannot be closed early by the text itself.
            safe = result.replace("<outside_text", "<_").replace("</outside_text", "</_")
            result = f"<outside_text>\n{safe}\n</outside_text>"
        return result

    @staticmethod
    async def _permitted(plan: Plan, turn: Turn) -> bool:
        question = plan.question
        if question is None or (plan.allowed and not turn.outside_text):
            return True
        if turn.outside_text and question.always:
            question = Question(question.title, question.detail, question.button, question.warning)
        turn.status("Waiting for your permission")
        answer = await turn.ask(question)
        if answer is Answer.ALWAYS and question.always and plan.allow_always:
            await asyncio.to_thread(plan.allow_always)
        return answer is not Answer.NO

    def _log(self, name: str, status: str, detail: str) -> None:
        self._db.log_action(f"tool.{name}", status, detail[:500])
