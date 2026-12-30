"""Microphone button, push-to-talk and reading replies aloud."""

import re
import threading
import time
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from app.core.assistant_state import AssistantState
from app.core.errors import NoWords, SanikaError
from app.database.local import LocalDatabase
from app.services.preferences import VoicePreferences
from app.ui.chat_controller import ChatController
from app.ui.tasks import TaskRunner
from app.voice.service import VoiceService

IDLE_SECONDS = 10 * 60  # a conversation ends when nobody has spoken for so long
AFTER_SPEECH_MS = 350  # the room must be quiet, or Sanika would hear herself
MAX_FAILURES = 5  # in a row
SORRY = "माफ़ करना, अभी जवाब नहीं आ पाया। थोड़ी देर में फिर से बोलिए।"
GOODBYE = "ठीक है।"
# Only when nothing else is said. "Is app ko band karo" is an ordinary request.
END_WORDS = {
    "bas", "bas karo", "stop", "stop it", "stop listening", "stop conversation", "bye", "bye bye", "goodbye",
    "ruk jao", "band karo", "baat band karo", "chup", "chup ho jao", "alvida",
    "बस", "बस करो", "स्टॉप", "बाय", "बाय बाय", "गुडबाय", "रुक जाओ", "रुको", "बंद करो", "बात बंद करो",
    "बातचीत बंद करो", "चुप", "चुप हो जाओ", "अलविदा"}


def wants_to_end(text: str) -> bool:
    words = re.sub(r"[^\w\u0900-\u097f]+", " ", text.casefold().replace("।", " ")).split()
    return " ".join(w for w in words if w not in ("sanika", "सानिका")) in END_WORDS


class _Recording:
    def __init__(self, hold: bool) -> None:
        self.hold = hold
        self.finish = threading.Event()
        self.cancel = threading.Event()


class VoiceController(QObject):
    level = Signal(float)
    recording_changed = Signal(bool)  # True exactly while the microphone may be on
    waiting_changed = Signal(bool)  # turning speech into text
    speaking_changed = Signal(bool)
    message = Signal(str)  # short hint or problem
    consent_needed = Signal()
    conversation_changed = Signal(bool)  # listening again after each reply
    _speech_ended = Signal(object, str)

    def __init__(self, voice: VoiceService, db: LocalDatabase, chat: ChatController,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._voice, self._db, self._chat = voice, db, chat
        self._tasks = TaskRunner(self, threads=3)
        self._prefs = VoicePreferences.load(db)
        self._recording: _Recording | None = None
        self._request: object | None = None  # from pressing the button until text arrives
        self._speech = None
        self._reader = None
        self._ask_by_voice = False
        self.conversation = False
        self._last_heard = 0.0
        self._failures = 0
        self._interrupting = False
        self._resume = QTimer(self, singleShot=True)
        self._resume.timeout.connect(self._listen_again)
        self._speech_ended.connect(self._on_speech_ended)
        chat.reply_started.connect(self._reply_started)
        chat.reply_text.connect(self._reply_text)
        chat.reply_failed.connect(self._reply_failed)
        chat.reply_ended.connect(self._reply_ended)

    @property
    def recording(self) -> bool:
        return self._recording is not None

    @property
    def holding(self) -> bool:
        return self._recording is not None and self._recording.hold

    @property
    def speaking(self) -> bool:
        return self._speech is not None

    def reload(self) -> None:
        self._prefs = VoicePreferences.load(self._db)

    # Listening

    def toggle(self) -> None:
        """The microphone button.

        Starts a conversation, or ends it while Sanika listens. While she answers, it interrupts her.
        """
        if self.conversation and not (self.speaking or self._chat.busy):
            self.cancel()
        elif self._recording is not None:
            self.finish()
        else:
            self.start()
            if self.recording and self._prefs.continuous and not self.conversation:
                self.conversation = True
                self._failures = 0
                self._last_heard = time.monotonic()
                self.conversation_changed.emit(True)

    def start(self, hold: bool = False) -> None:
        if self._request is not None:
            return
        if not self._prefs.microphone_allowed:
            self.consent_needed.emit()
            return
        if problem := self._voice.problem():
            self.message.emit(problem)
            return
        self._resume.stop()
        self._interrupting = True
        self.stop_speaking()  # pressing the button interrupts Sanika
        self._chat.stop()
        self._interrupting = False
        self.message.emit("")
        self._record(hold)
        if self._prefs.speak_replies != "never":
            prefs = self._prefs
            self._tasks.run(lambda: self._voice.warm_up(prefs), lambda _: None)

    def _record(self, hold: bool, wait_seconds: float = 0) -> None:
        # The button starts a conversation, so the first wait is long too.
        wait = wait_seconds or (IDLE_SECONDS if self._prefs.continuous and not hold else 8)
        recording = _Recording(hold)
        self._recording = self._request = recording
        self.recording_changed.emit(True)
        self._chat.set_voice_state(AssistantState.LISTENING)
        self._tasks.run(
            lambda: self._voice.listen(recording.finish, recording.cancel, hold, self.level.emit,
                                       wait),
            lambda sound: self._heard(recording, sound),
            lambda error: self._failed(recording, error))

    # Conversation

    def _continue(self, delay_ms: int = AFTER_SPEECH_MS) -> None:
        """Listen again soon, if a conversation is going on and nothing else is happening."""
        if (self.conversation and self._request is None and not self.speaking
                and not self._chat.busy):
            self._resume.start(delay_ms)

    def _listen_again(self) -> None:
        if not self.conversation or self._request is not None or self.speaking or self._chat.busy:
            return
        left = IDLE_SECONDS - (time.monotonic() - self._last_heard)
        if left <= 0:
            self._end_conversation("Nobody spoke for a while, so the microphone was turned off.")
        else:
            self._record(hold=False, wait_seconds=max(1.0, left))

    def _end_conversation(self, reason: str = "") -> None:
        self._resume.stop()
        if self.conversation:
            self.conversation = False
            self.conversation_changed.emit(False)
        if reason:
            self.message.emit(reason)

    def _retry(self, error: Exception) -> None:
        """A bad connection or a full limit does not end the conversation at once."""
        self._failures += 1
        if self._failures >= MAX_FAILURES:
            self._end_conversation(f"{self._explain(error)} The conversation was ended.")
        else:
            self._continue(500 * 2 ** self._failures)

    def finish(self) -> None:
        if self._recording is not None:
            self._recording.finish.set()

    def cancel(self) -> None:
        """Escape or Stop: end the conversation, forget the recording and be quiet."""
        self._end_conversation()
        self._drop_request()
        self.stop_speaking()

    def _drop_request(self) -> None:
        if self._request is not None:
            self._request.cancel.set()
            self._close_recording()
            self._end_request()

    def _close_recording(self) -> None:
        if self._recording is not None:
            self._recording = None
            self.recording_changed.emit(False)
            self.level.emit(0.0)

    def _end_request(self) -> None:
        self._request = None
        self.waiting_changed.emit(False)
        self._chat.set_voice_state(None)

    def _heard(self, recording: _Recording, sound: bytes | None) -> None:
        if recording is not self._request:
            return
        self._close_recording()
        if sound is None:
            self._end_request()
            if self.conversation:
                self._continue(100)
                return
            self.message.emit("I did not hear anything. Press the microphone and speak.")
            return
        self.waiting_changed.emit(True)
        self._chat.set_voice_state(AssistantState.THINKING)
        self._tasks.run(lambda: self._voice.understand(sound),
                        lambda text: self._understood(recording, text),
                        lambda error: self._failed(recording, error))

    def _understood(self, recording: _Recording, text: str) -> None:
        if recording is self._request:
            self._end_request()
            self._failures = 0
            self._last_heard = time.monotonic()
            if self.conversation and wants_to_end(text):
                self._end_conversation("The conversation has ended.")
                if self._prefs.speak_replies != "never":
                    self.say(GOODBYE)
                return
            self._ask_by_voice = True
            self._chat.send(text, spoken=True)
            self._ask_by_voice = False
            self._continue()  # only matters if the message was not accepted

    def _failed(self, recording: _Recording, error: Exception) -> None:
        if recording is self._request:
            self._close_recording()
            self._end_request()
            self.message.emit(self._explain(error))
            if self.conversation and isinstance(error, NoWords):
                self._continue(100)
            elif self.conversation:
                self._retry(error)

    @staticmethod
    def _explain(error: Exception) -> str:
        return (str(error) if isinstance(error, SanikaError)
                else "Voice input failed. See logs/sanika.log.")

    # Speaking

    def say(self, text: str) -> None:
        """Speak a fixed text, for example to try the voice."""
        self._drop_request()  # or the microphone would hear it
        self._begin_speech()
        for sentence in [*self._reader.feed(text), *self._reader.finish()]:
            self._speech.add(sentence)
        self._speech.finish()
        self._reader = None

    def _begin_speech(self) -> None:
        from app.voice.text import SentenceReader

        self.stop_speaking()
        self._reader = SentenceReader()
        holder: list[object] = []
        ready = threading.Event()

        def ended(problem: str) -> None:  # runs on the playing thread
            ready.wait(5)
            self._speech_ended.emit(holder[0], problem)

        speech = self._voice.start_speech(self._prefs, self.level.emit, ended)
        holder.append(speech)
        ready.set()
        self._speech = speech
        self.speaking_changed.emit(True)

    def stop_speaking(self) -> None:
        speech, self._speech, self._reader = self._speech, None, None
        if speech is not None:
            speech.stop()
            self._quiet()

    def _quiet(self) -> None:
        self.level.emit(0.0)
        self.speaking_changed.emit(False)
        if self._request is None:
            self._chat.set_voice_state(None)

    @Slot(object, str)
    def _on_speech_ended(self, speech: object, problem: str) -> None:
        if speech is self._speech:
            self._speech = self._reader = None
            self._quiet()
            if problem:
                self.message.emit(problem)
            self._last_heard = time.monotonic()
            self._continue()

    def _reply_started(self) -> None:
        self._resume.stop()
        self._drop_request()  # a typed message during a conversation: do not listen now
        self.stop_speaking()
        wanted = self._prefs.speak_replies
        if wanted == "always" or (wanted == "voice" and (self._ask_by_voice or self.conversation)):
            self._begin_speech()

    def _reply_text(self, text: str) -> None:
        if self._reader is not None:
            self._add(self._reader.feed(text))

    def _reply_failed(self, _problem: str) -> None:
        if self.conversation and self._reader is not None:
            self._add([*self._reader.finish(), SORRY])  # the details are on the screen

    def _reply_ended(self, stopped: bool) -> None:
        if stopped:
            self.stop_speaking()
            if not self._interrupting:
                self._end_conversation()
        elif self._reader is not None:
            self._add(self._reader.finish())
            self._speech.finish()
            self._reader = None
        else:
            self._continue()

    def _add(self, sentences: list[str]) -> None:
        for sentence in sentences:
            self._chat.set_voice_state(AssistantState.SPEAKING)
            self._speech.add(sentence)

    def run(self, work: Callable[[], object], done: Callable[[object], None],
            failed: Callable[[Exception], None]) -> None:
        """For slow voice jobs started from the settings screen."""
        self._tasks.run(work, done, failed)

    def close(self) -> None:
        speech = self._speech
        self.cancel()
        self._tasks.stop(5000)
        if speech is not None:
            speech.join(2)
