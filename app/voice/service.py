"""What the rest of the app uses for voice.

The audio libraries are imported only when voice is used, to keep start-up fast.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.errors import NoWords
from app.services.preferences import VoicePreferences

if TYPE_CHECKING:
    from app.ai.service import AIService
    from app.voice.speech import Speech
    from app.voice.synthesizer import Synthesizer


class VoiceService:
    def __init__(self, voices_dir: Path, ai: AIService) -> None:
        self.voices_dir = voices_dir
        self._ai = ai
        self._synthesizer: Synthesizer | None = None
        self._lock = threading.Lock()

    # Separate methods, so that tests can replace the real devices.
    def open_microphone(self):
        from app.voice.audio import Microphone

        return Microphone()

    def open_output(self, rate: int):
        from app.voice.audio import Output

        return Output(rate)

    def synthesizer(self) -> Synthesizer:
        from app.voice.synthesizer import Synthesizer

        with self._lock:
            if self._synthesizer is None:
                self._synthesizer = Synthesizer(self.voices_dir)
            return self._synthesizer

    def warm_up(self, prefs: VoicePreferences) -> None:
        """Prepare the voice while the user is still talking."""
        self.synthesizer().warm_up(prefs.natural_voice)

    def reads_naturally(self, prefs: VoicePreferences) -> bool:
        from app.voice.voice_files import NATURAL

        return bool(prefs.natural_voice) and NATURAL.is_installed(self.voices_dir)

    def close(self) -> None:
        if self._synthesizer is not None:
            self._synthesizer.release()

    def preload(self) -> None:
        """Load the libraries early, or the first words would be missed. Opens no microphone."""
        import app.voice.audio
        import app.voice.recorder  # noqa: F401

    def problem(self) -> str | None:
        """Why listening is impossible, or None. Makes no network call."""
        from app.ai.service import NO_SPEECH_KEY

        return NO_SPEECH_KEY if self._ai.speech_service() is None else None

    def listen(self, finish: threading.Event, cancel: threading.Event, hold: bool,
               on_level: Callable[[float], None], wait_seconds: float = 8) -> bytes | None:
        """Record one request. Blocks. Returns None if nothing was said."""
        from app.voice.recorder import record

        with self.open_microphone() as microphone:
            return record(microphone, finish, cancel, hold, on_level, round(wait_seconds * 1000))

    def understand(self, sound: bytes) -> str:
        """Speech to text. Blocks. The recording is kept in memory only."""
        from app.voice.audio import to_wav

        text = self._ai.transcribe(to_wav(sound)).strip()
        if not text:
            raise NoWords("I could not make out any words. Please try again.")
        return text

    def start_speech(self, prefs: VoicePreferences, on_level: Callable[[float], None],
                     on_end: Callable[[str], None]) -> Speech:
        from app.voice.speech import Speech

        def create(text: str):
            return self.synthesizer().speak(text, prefs.voice_id, prefs.speed_percent / 100,
                                            prefs.natural_voice)

        return Speech(create, self.open_output, prefs.volume_percent / 100, on_level, on_end,
                      join=self.reads_naturally(prefs))
