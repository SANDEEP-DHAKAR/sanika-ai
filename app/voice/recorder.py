"""Records one spoken request and stops by itself when the speaker pauses."""

import threading
from collections import deque
from collections.abc import Callable
from typing import Protocol

import numpy as np
import webrtcvad

from app.core.errors import VoiceError
from app.voice.audio import FRAME_MS, MIC_RATE, loudness

START_MS = 120  # this much speech counts as "started talking"
PAUSE_MS = 1000  # this much silence counts as "finished"
WAIT_MS = 8000  # give up if nobody speaks
LONGEST_MS = 60_000
LEAD_MS = 300  # keep a little sound from before the first word


class Source(Protocol):
    def read(self) -> bytes: ...


def record(source: Source, finish: threading.Event, cancel: threading.Event,
           hold: bool, on_level: Callable[[float], None],
           wait_ms: int = WAIT_MS) -> bytes | None:
    """Return 16 kHz sound, or None if nothing was said.

    With hold=True (push-to-talk) pauses are ignored until 'finish' is set.
    """
    vad = webrtcvad.Vad(2)
    lead: deque[bytes] = deque(maxlen=LEAD_MS // FRAME_MS)
    kept: list[bytes] = []
    voiced_run = silent_run = voiced_total = elapsed = 0
    started = heard_any_sound = False

    while not finish.is_set():
        if cancel.is_set():
            return None
        frame = source.read()
        elapsed += FRAME_MS
        samples = np.frombuffer(frame, dtype=np.int16)
        heard_any_sound = heard_any_sound or bool(samples.any())
        on_level(loudness(samples))
        if vad.is_speech(frame, MIC_RATE):
            voiced_run, silent_run = voiced_run + FRAME_MS, 0
            voiced_total += FRAME_MS
        else:
            voiced_run, silent_run = 0, silent_run + FRAME_MS

        if started:
            kept.append(frame)
            if (not hold and silent_run >= PAUSE_MS) or len(kept) * FRAME_MS >= LONGEST_MS:
                break
        else:
            lead.append(frame)
            if voiced_run >= START_MS:
                started = True
                kept.extend(lead)
            elif elapsed >= (LONGEST_MS if hold else wait_ms):
                break

    if cancel.is_set():
        return None
    if not heard_any_sound and elapsed >= 500:
        raise VoiceError("The microphone sends only silence. Check that it is not muted and is "
                         "allowed in Windows Settings > Privacy > Microphone.")
    return b"".join(kept) if started and voiced_total >= 200 else None
