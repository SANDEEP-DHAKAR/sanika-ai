"""Microphone input, speaker output and WAV conversion."""

import io
import wave
from dataclasses import dataclass

import numpy as np
import sounddevice as sd

from app.core.errors import VoiceError

MIC_RATE = 16_000
FRAME_MS = 30
FRAME_SAMPLES = MIC_RATE * FRAME_MS // 1000


@dataclass(frozen=True)
class Audio:
    samples: np.ndarray  # mono, 16-bit
    rate: int


def to_wav(pcm: bytes, rate: int = MIC_RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(pcm)
    return buffer.getvalue()


def from_wav(data: bytes) -> Audio:
    with wave.open(io.BytesIO(data)) as file:
        samples = np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16)
        if file.getnchannels() > 1:
            samples = samples[::file.getnchannels()]
        return Audio(samples, file.getframerate())


def loudness(samples: np.ndarray) -> float:
    """0 to 1, scaled so that normal speech moves the bars well."""
    if not len(samples):
        return 0.0
    rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2))) / 32768
    return min(1.0, rms * 7)


class Microphone:
    """Open only inside a 'with' block, so it can never be left on."""

    def __init__(self) -> None:
        try:
            self._stream = sd.RawInputStream(
                samplerate=MIC_RATE, blocksize=FRAME_SAMPLES, channels=1, dtype="int16")
        except (sd.PortAudioError, ValueError) as exc:
            raise VoiceError("No microphone could be opened. Check that it is connected and "
                             "allowed in Windows Settings > Privacy > Microphone.") from exc

    def __enter__(self) -> "Microphone":
        try:
            self._stream.start()
        except sd.PortAudioError as exc:
            self._stream.close()
            raise VoiceError("The microphone could not be started. Another app may be using it.") from exc
        return self

    def read(self) -> bytes:
        try:
            data, _ = self._stream.read(FRAME_SAMPLES)
        except sd.PortAudioError as exc:
            raise VoiceError("The microphone stopped working.") from exc
        return bytes(data)

    def __exit__(self, *_exc) -> None:
        self._stream.abort(ignore_errors=True)
        self._stream.close(ignore_errors=True)


class Output:
    """The speakers. write() returns when there is room for more sound."""

    def __init__(self, rate: int) -> None:
        self.rate = rate
        try:
            self._stream = sd.OutputStream(samplerate=rate, channels=1, dtype="int16")
            self._stream.start()
        except (sd.PortAudioError, ValueError) as exc:
            raise VoiceError("No speaker or headphone could be opened.") from exc

    def write(self, samples: np.ndarray) -> None:
        try:
            self._stream.write(samples.reshape(-1, 1))
        except sd.PortAudioError as exc:
            raise VoiceError("The speaker stopped working.") from exc

    def close(self, at_once: bool) -> None:
        if at_once:
            self._stream.abort(ignore_errors=True)
        else:
            self._stream.stop(ignore_errors=True)  # lets the last sound finish
        self._stream.close(ignore_errors=True)
