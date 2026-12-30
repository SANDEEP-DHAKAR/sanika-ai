"""Stand-ins for the microphone and speakers."""

import threading
import time

import numpy as np

from app.voice.audio import FRAME_SAMPLES, MIC_RATE


def speech_like(ms: int) -> np.ndarray:
    """A buzzing vowel sound that the speech detector accepts as a voice."""
    t = np.arange(MIC_RATE * ms // 1000) / MIC_RATE
    wave = sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 25))
    return (wave * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)) * 5000).astype(np.int16)


def quiet(ms: int) -> np.ndarray:
    return np.random.default_rng(1).integers(-20, 20, MIC_RATE * ms // 1000).astype(np.int16)


class FakeMicrophone:
    sound = np.concatenate([quiet(300), speech_like(900), quiet(1500)])
    delay = 0.0  # seconds per frame
    open_now = 0
    reads = 0
    error: Exception | None = None

    def __init__(self) -> None:
        if FakeMicrophone.error:
            raise FakeMicrophone.error
        self._position = FakeMicrophone.reads = 0

    def __enter__(self):
        FakeMicrophone.open_now += 1
        return self

    def read(self) -> bytes:
        time.sleep(self.delay)
        FakeMicrophone.reads += 1
        frame = self.sound[self._position:self._position + FRAME_SAMPLES]
        self._position += FRAME_SAMPLES
        if len(frame) < FRAME_SAMPLES:
            frame = quiet(30)
        return frame.tobytes()

    def __exit__(self, *_exc) -> None:
        FakeMicrophone.open_now -= 1


class FakeOutput:
    played: list = []  # (rate, number of samples)
    closed: list[bool] = []
    block: threading.Event | None = None  # when set, playing is slow

    def __init__(self, rate: int) -> None:
        self.rate = rate

    def write(self, samples) -> None:
        FakeOutput.played.append((self.rate, len(samples)))
        if FakeOutput.block is not None:
            FakeOutput.block.wait(0.02)

    def close(self, at_once: bool) -> None:
        FakeOutput.closed.append(at_once)
