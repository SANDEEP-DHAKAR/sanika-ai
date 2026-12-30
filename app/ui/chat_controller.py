"""Connects the chat widgets to the AI and keeps Sanika's state up to date."""

import asyncio
import logging
from collections.abc import Callable
from concurrent.futures import Future, InvalidStateError

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from app.ai.service import AIService
from app.core.assistant_state import AssistantState
from app.core.conversation import MAX_MESSAGE_CHARS, Conversation, ConversationList, Message, Role, clean_title
from app.core.errors import AIError
from app.database.history import HistoryStore
from app.tools.base import Answer, Question, Turn
from app.ui.tasks import TaskRunner

log = logging.getLogger(__name__)


NOTHING_FOUND = ("*Nothing was found on the web. Anything above is from the AI's own knowledge "
                 "and may be wrong or old.*")


def list_sources(sources: dict[str, str]) -> str:
    """Written by the app from what was really opened, so a source cannot be made up."""
    def clean(title: str) -> str:
        return "".join(c for c in " ".join(title.split())[:120] if c not in "[]<>\\`*_")
    links = (f"- [{clean(title) or 'Page'}](<{url.replace('<', '%3C').replace('>', '%3E')}>)"
             for url, title in list(sources.items())[:6])
    return "**Sources**\n" + "\n".join(links)


class _Reply(QObject):
    """One running request. Its signals carry text from the network thread to the UI thread."""

    piece = Signal(object, str)
    finished = Signal(object, str)  # the second value is the problem, empty if none
    status = Signal(object, str)
    asked = Signal(object, object, object)  # reply, Question, Future for the Answer

    def __init__(self, conversation: Conversation, message: Message) -> None:
        super().__init__()
        self.conversation, self.message = conversation, message
        self.buffer: list[str] = []
        self.future: Future | None = None
        self.turn = Turn(self._ask, lambda text: self.status.emit(self, text))

    async def _ask(self, question: Question) -> Answer:
        """Runs on the network thread and waits for the user's answer."""
        answer: Future = Future()
        self.asked.emit(self, question, answer)
        return await asyncio.wrap_future(answer)

    async def run(self, ai: AIService, history: list[Message], spoken: bool) -> None:
        problem = ""
        self.turn.user_text = "\n".join(m.text for m in history if m.role is Role.USER)
        try:
            async for text in ai.reply(history, spoken, self.turn):
                self.piece.emit(self, text)
        except AIError as exc:
            problem = str(exc)
        except Exception:  # cancelling is not an Exception, so it passes through
            log.exception("Reply failed unexpectedly")
            problem = "Something went wrong. See logs/sanika.log."
        self.finished.emit(self, problem)


class ChatController(QObject):
    message_added = Signal(object)  # Message
    message_updated = Signal(object)  # Message
    conversation_changed = Signal()
    list_changed = Signal()
    state_changed = Signal(object)  # AssistantState
    busy_changed = Signal(bool)
    reply_started = Signal()
    reply_text = Signal(str)  # new part of the reply
    reply_failed = Signal(str)  # comes just before reply_ended
    reply_ended = Signal(bool)  # True if the user stopped it
    permission_needed = Signal(object, object)  # Question, function that takes the Answer
    permission_closed = Signal()  # the question no longer matters

    def __init__(self, ai: AIService, store: HistoryStore, tasks: TaskRunner,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ai, self._store, self._tasks = ai, store, tasks
        # One thread only, so that changes reach the disk in the order they were made.
        self._disk = TaskRunner(self, threads=1)
        self._opening: str | None = None  # chat being read from disk
        self._deleted: set[str] = set()
        self.conversations = ConversationList()
        self._base_state = AssistantState.OFFLINE
        self._voice_state: AssistantState | None = None
        self._ready = False
        self._reply: _Reply | None = None
        # Text is drawn in small groups, because redrawing every word would waste CPU.
        self._draw = QTimer(self, singleShot=True)
        self._draw.timeout.connect(self._flush)

    @property
    def messages(self) -> list[Message]:
        return self.conversations.current.messages

    @property
    def busy(self) -> bool:
        return self._reply is not None

    @property
    def state(self) -> AssistantState:
        """Listening and speaking are shown in preference to writing."""
        return self._voice_state or self._base_state

    def set_state(self, state: AssistantState) -> None:
        self._base_state = state
        self.state_changed.emit(self.state)

    def set_voice_state(self, state: AssistantState | None) -> None:
        if state is not self._voice_state:
            self._voice_state = state
            self.state_changed.emit(self.state)

    def refresh_ready(self) -> None:
        """Check again whether a key and model are set."""
        self._tasks.run(self._ai.problem, self._show_ready)

    def _show_ready(self, problem: str | None) -> None:
        self._ready = problem is None
        if not self.busy:
            self._rest()

    def _rest(self) -> None:
        self.set_state(AssistantState.IDLE if self._ready else AssistantState.OFFLINE)

    # Sending

    def send(self, text: str, spoken: bool = False) -> None:
        text = text.strip()
        if self.busy or not text or len(text) > MAX_MESSAGE_CHARS:
            return
        self._opening = None
        conversation = self.conversations.current
        self._save(conversation, self._add(conversation, Role.USER, text))
        self.conversations.sort()
        self.list_changed.emit()
        self._ask(spoken)

    def retry(self) -> None:
        """Ask the last question again, dropping what came after it."""
        if self.busy or not any(m.role is Role.USER for m in self.messages):
            return
        dropped = []
        while self.messages[-1].role is not Role.USER:
            dropped.append(self.messages.pop())
        ids = [m.id for m in dropped if m.role is Role.ASSISTANT]
        if ids:
            self._write(lambda: self._store.delete_messages(ids))
        self.conversation_changed.emit()
        self._ask()

    def _ask(self, spoken: bool = False) -> None:
        conversation = self.conversations.current
        history = list(conversation.messages)
        reply = _Reply(conversation, self._add(conversation, Role.ASSISTANT, ""))
        reply.piece.connect(self._on_piece)
        reply.finished.connect(self._on_finished)
        reply.status.connect(self._on_status)
        reply.asked.connect(self._on_asked)
        self._reply = reply
        self.busy_changed.emit(True)
        self.reply_started.emit()
        self.set_state(AssistantState.THINKING)
        reply.future = self._ai.worker.submit(reply.run(self._ai, history, spoken))

    def stop(self) -> None:
        reply = self._reply
        if reply is None:
            return
        reply.future.cancel()
        self._end(reply, "Stopped.", stopped=True)

    @Slot(object, str)
    def _on_piece(self, reply: _Reply, text: str) -> None:
        if reply is not self._reply:
            return  # stopped a moment ago
        reply.buffer.append(text)
        if self._base_state is not AssistantState.WRITING:
            self.set_state(AssistantState.WRITING)
        if not self._draw.isActive():
            self._draw.start(50 + len(reply.message.text) // 50)

    @Slot(object, str)
    def _on_status(self, reply: _Reply, text: str) -> None:
        if reply is self._reply:
            self._flush()
            reply.message.status = text
            self.set_state(AssistantState.THINKING)
            self.message_updated.emit(reply.message)

    @Slot(object, object, object)
    def _on_asked(self, reply: _Reply, question: Question, future: Future) -> None:
        def give(answer: Answer) -> None:
            try:
                future.set_result(answer)
            except InvalidStateError:
                pass  # stopped in the meantime
        if reply is self._reply:
            self.permission_needed.emit(question, give)
        else:
            give(Answer.NO)

    def _flush(self) -> None:
        reply = self._reply
        if reply is not None and reply.buffer:
            reply.message.status = ""
            text = "".join(reply.buffer)
            reply.buffer.clear()
            reply.message.text += text
            self.message_updated.emit(reply.message)
            self.reply_text.emit(text)

    @Slot(object, str)
    def _on_finished(self, reply: _Reply, problem: str) -> None:
        if reply is self._reply:
            if not problem and not reply.message.text and not reply.buffer:
                problem = "The AI sent an empty reply."
            self._end(reply, problem)

    def _end(self, reply: _Reply, problem: str, stopped: bool = False) -> None:
        self._draw.stop()
        self._flush()
        self._reply = None
        reply.message.status = ""
        self.permission_closed.emit()
        if reply.message.text and reply.turn.sources:  # shown, but not read aloud
            reply.message.text += "\n\n" + list_sources(reply.turn.sources)
        elif reply.message.text and reply.turn.looked_up and not stopped:
            reply.message.text += "\n\n" + NOTHING_FOUND
        if reply.message.text:
            self.message_updated.emit(reply.message)
        if not reply.message.text:
            reply.conversation.messages.remove(reply.message)
            if reply.conversation is self.conversations.current:
                self.conversation_changed.emit()
        else:
            self._save(reply.conversation, reply.message)
        if problem:
            self._add(reply.conversation, Role.NOTICE, problem, can_retry=True)
        self.busy_changed.emit(False)
        if problem and not stopped:
            self.reply_failed.emit(problem)
        self.reply_ended.emit(stopped)
        self.refresh_ready()
        self._rest()

    def _add(self, conversation: Conversation, role: Role, text: str,
             can_retry: bool = False) -> Message:
        message = conversation.add(role, text, can_retry)
        if conversation is self.conversations.current:
            self.message_added.emit(message)
        return message

    # Saving

    def _save(self, conversation: Conversation, message: Message) -> None:
        if conversation.id in self._deleted:
            return
        chat = (conversation.id, conversation.title, conversation.last_at)
        self._write(lambda: self._store.save_message(*chat, message))

    def _write(self, work: Callable[[], None]) -> None:
        self._disk.run(work, lambda _: None, self._write_failed)

    def _write_failed(self, _error: Exception) -> None:
        self._add(self.conversations.current, Role.NOTICE,
                  "The last change could not be saved to disk. See logs/sanika.log.")

    # Conversations

    def load_list(self) -> None:
        """Read the titles. Also used after a sync has downloaded chats."""
        self._disk.run(self._store.conversations, self._show_list)

    def _show_list(self, stored: list[Conversation]) -> None:
        self.conversations.merge([c for c in stored if c.id not in self._deleted])
        self.list_changed.emit()

    def new(self) -> None:
        self._opening = None
        self.conversations.new()
        self.conversation_changed.emit()
        self.list_changed.emit()

    def select(self, conversation_id: str) -> None:
        conversation = self.conversations.find(conversation_id)
        if conversation is None:
            return
        self._opening = conversation_id
        if conversation.loaded:
            self._open(conversation)
            return
        self._disk.run(lambda: self._store.messages(conversation_id),
                       lambda messages: self._read(conversation, messages), self._read_failed)

    def _read(self, conversation: Conversation, messages: list[Message]) -> None:
        if not conversation.loaded:
            conversation.messages, conversation.loaded = messages, True
            if messages and messages[-1].role is Role.USER:
                conversation.add(Role.NOTICE, "This question has no reply yet.", can_retry=True)
        if self._opening == conversation.id:  # nothing else was chosen meanwhile
            self._open(conversation)

    def _read_failed(self, _error: Exception) -> None:
        self._opening = None
        self._add(self.conversations.current, Role.NOTICE, "That chat could not be opened.")
        self.list_changed.emit()

    def _open(self, conversation: Conversation) -> None:
        self._opening = None
        self.conversations.current = conversation
        self.conversation_changed.emit()
        self.list_changed.emit()

    def rename(self, conversation_id: str, title: str) -> None:
        conversation, title = self.conversations.find(conversation_id), clean_title(title)
        if conversation is None or conversation.is_empty or not title:
            return
        conversation.title = title
        self._write(lambda: self._store.rename(conversation_id, title))
        self.list_changed.emit()

    def delete(self, conversation_id: str) -> None:
        conversation = self.conversations.find(conversation_id)
        if conversation is None or conversation.is_empty:
            return
        if self._reply is not None and self._reply.conversation is conversation:
            self.stop()
        self._deleted.add(conversation_id)
        was_current = conversation is self.conversations.current
        self.conversations.remove(conversation_id)
        self._write(lambda: self._store.delete(conversation_id))
        if was_current:
            self.conversation_changed.emit()
        self.list_changed.emit()

    def search(self, words: str, show: Callable[[set[str]], None]) -> None:
        self._disk.run(lambda: self._store.search(words), show)

    def close(self) -> None:
        """Stop a running reply and finish every save before the app closes."""
        self.stop()
        self._disk.stop(drop_waiting=False)
