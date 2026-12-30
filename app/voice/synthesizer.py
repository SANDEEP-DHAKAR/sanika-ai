"""Turns text into sound, offline.

The natural voice reads everything. Without it, Piper reads Hindi script and Windows the rest.
"""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from app.core.errors import VoiceError
from app.voice.audio import Audio, from_wav
from app.voice.text import is_hindi
from app.voice.voice_files import HINDI, NATURAL

log = logging.getLogger(__name__)
PREFERRED = "heera"  # Indian English, female
IDLE_SECONDS = 300  # then the natural voice gives its 400 MB of memory back


def _windows_speech(text: str, voice_id: str, speed: float) -> bytes:
    """Windows objects stay inside this function: keeping one until exit crashes Python."""
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer, VoiceGender
    from winrt.windows.storage.streams import DataReader

    voices = {v.id.rsplit("\\", 1)[-1]: v for v in SpeechSynthesizer.all_voices}
    female = [v for v in voices.values() if v.gender == VoiceGender.FEMALE]
    voice = (voices.get(voice_id)
             or next((v for v in female if PREFERRED in v.display_name.lower()), None)
             or next(iter(female), None))
    if voice is None:
        raise VoiceError("Windows has no female voice installed. Add one in Windows Settings > "
                         "Time & language > Speech.")
    synthesizer = SpeechSynthesizer()
    synthesizer.voice = voice
    synthesizer.options.speaking_rate = speed
    stream = synthesizer.synthesize_text_to_stream_async(text).get()
    reader = DataReader(stream.get_input_stream_at(0))
    reader.load_async(stream.size).get()
    data = bytearray(stream.size)
    reader.read_bytes(data)
    reader.close()
    stream.close()
    synthesizer.close()
    return bytes(data)


def _allow_waiting() -> None:
    """Windows speech can only be waited for on a thread set up like this."""
    from winrt.runtime import ApartmentType, init_apartment

    init_apartment(ApartmentType.MULTI_THREADED)


class Synthesizer:
    def __init__(self, voices_dir: Path) -> None:
        self._dir = voices_dir
        self._piper = None
        self._natural = None
        self._idle: threading.Timer | None = None
        self._lock = threading.Lock()
        self._windows = ThreadPoolExecutor(1, "windows-voice", initializer=_allow_waiting)

    def has_natural(self) -> bool:
        return NATURAL.is_installed(self._dir)

    def warm_up(self, natural_voice: str = "") -> None:
        """The first sentence is slow, so make it one that nobody waits for."""
        if (natural_voice and self.has_natural()) or HINDI.is_installed(self._dir):
            self.speak("नमस्ते", natural_voice=natural_voice)

    def _speak_naturally(self, text: str, voice: str, speed: float) -> Audio:
        from app.voice.supertonic import Supertonic

        with self._lock:
            if self._natural is None:
                self._natural = Supertonic(NATURAL.location(self._dir))
            # Always the Hindi accent, also for English. Changing it between two sentences
            # makes her sound like another person (about 20 Hz higher).
            sound = self._natural.speak(text, voice, speed, "hi")
            if self._idle is not None:
                self._idle.cancel()
            self._idle = threading.Timer(IDLE_SECONDS, self.release)
            self._idle.daemon = True
            self._idle.start()
        return sound

    def release(self) -> None:
        with self._lock:
            self._natural = None
            if self._idle is not None:
                self._idle.cancel()
                self._idle = None

    def speak(self, text: str, voice_id: str = "", speed: float = 1.0,
              natural_voice: str = "") -> Audio:
        if natural_voice and self.has_natural():
            return self._speak_naturally(text, natural_voice, speed)
        if is_hindi(text):
            if not HINDI.is_installed(self._dir):
                raise VoiceError("The Hindi voice is not installed. Download it in Voice settings.")
            return self._hindi(text, speed)
        try:
            return from_wav(self._windows.submit(_windows_speech, text, voice_id, speed).result())
        except OSError as exc:
            log.exception("Windows speech failed")
            raise VoiceError("Windows could not create speech.") from exc

    def _hindi(self, text: str, speed: float) -> Audio:
        from piper_tts import PiperVoice, SynthesisConfig

        with self._lock:
            if self._piper is None:
                self._piper = PiperVoice.load(HINDI.location(self._dir) / HINDI.files[0].path)
            chunks = list(self._piper.synthesize(text, SynthesisConfig(length_scale=1 / speed)))
        if not chunks:
            return Audio(np.zeros(0, dtype=np.int16), 22_050)
        return Audio(np.concatenate([c.audio_int16_array for c in chunks]), chunks[0].sample_rate)
