"""Speaks sentences one after another and can be interrupted at any moment.

One thread creates sound while another plays it, so there is no gap between sentences.
"""

import logging
import queue
import threading
from collections.abc import Callable

import numpy as np

from app.core.errors import SanikaError
from app.voice.audio import Audio, Output, loudness

log = logging.getLogger(__name__)
CHUNK_SECONDS = 0.04  # also how quickly an interruption is noticed
PAUSE_SECONDS = 0.18  # between sentences
SHORT, LONG = 20, 160  # characters spoken in one breath
FIRST = 40  # she begins soon; each breath may be twice as long as the last, so no gap appears
WAIT_SECONDS = 0.6  # for the rest of a short text


class Speech:
    def __init__(self, create: Callable[[str], Audio], open_output: Callable[[int], Output],
                 volume: float, on_level: Callable[[float], None],
                 on_end: Callable[[str], None], join: bool = False) -> None:
        """on_end receives a problem, or an empty text. It is called exactly once.

        With join=True short sentences are spoken together. The natural voice changes its
        pitch between separate pieces, so one long piece sounds more like one person.
        """
        self._join = join
        self._next: str | None = None  # taken from the queue, but too long for this breath
        self._ended = False
        self._limit = FIRST
        self._create, self._open, self._volume = create, open_output, volume
        self._on_level, self._on_end = on_level, on_end
        self._texts: queue.Queue[str | None] = queue.Queue()
        self._sounds: queue.Queue[Audio | None] = queue.Queue(maxsize=2)
        self._stop = threading.Event()
        self._problem = ""
        self._maker = threading.Thread(target=self._make, name="speech-make", daemon=True)
        self._player = threading.Thread(target=self._play, name="speech-play", daemon=True)
        self._maker.start()
        self._player.start()

    def add(self, sentence: str) -> None:
        self._texts.put(sentence)

    def finish(self) -> None:
        """No more sentences will come."""
        self._texts.put(None)

    def stop(self) -> None:
        """Be quiet now. Returns at once."""
        self._stop.set()
        self._texts.put(None)

    def join(self, timeout: float) -> None:
        self._maker.join(timeout)
        self._player.join(timeout)

    def _make(self) -> None:
        try:
            while (text := self._next_text()) is not None and not self._stop.is_set():
                self._hand_over(self._create(text))
        except SanikaError as exc:
            self._problem = str(exc)
        except Exception:
            log.exception("Speech could not be created")
            self._problem = "Sanika's voice stopped working. See logs/sanika.log."
        self._hand_over(None)

    def _next_text(self) -> str | None:
        if self._next is not None:
            text, self._next = self._next, None
        else:
            text = None if self._ended else self._texts.get()
        if text is None or not self._join:
            return text
        while not self._ended:
            try:
                more = self._texts.get(timeout=WAIT_SECONDS if len(text) < SHORT else 0.01)
            except queue.Empty:
                break
            if more is None:
                self._ended = True
            elif len(text) + len(more) > self._limit:
                self._next = more
                break
            else:
                text = f"{text} {more}"
        self._limit = min(LONG, self._limit * 2)
        return text

    def _hand_over(self, sound: Audio | None) -> None:
        while not self._stop.is_set():
            try:
                self._sounds.put(sound, timeout=0.1)
                return
            except queue.Full:
                continue

    def _next_sound(self) -> Audio | None:
        while not self._stop.is_set():
            try:
                return self._sounds.get(timeout=0.1)
            except queue.Empty:
                continue
        return None

    def _play(self) -> None:
        output: Output | None = None
        try:
            while (sound := self._next_sound()) is not None:
                if output is not None and output.rate != sound.rate:
                    output.close(at_once=False)
                    output = None
                if output is None:
                    output = self._open(sound.rate)
                self._write(output, sound)
        except SanikaError as exc:
            self._problem = str(exc)
        except Exception:
            log.exception("Speech could not be played")
            self._problem = "Sanika's voice stopped working. See logs/sanika.log."
        finally:
            if output is not None:
                output.close(at_once=self._stop.is_set())
            self._stop.set()  # releases the other thread if playing failed
            self._on_level(0.0)
            self._on_end(self._problem)

    def _write(self, output: Output, sound: Audio) -> None:
        pause = np.zeros(int(sound.rate * PAUSE_SECONDS), dtype=np.int16)
        samples = np.concatenate([(sound.samples * self._volume).astype(np.int16), pause])
        size = int(sound.rate * CHUNK_SECONDS)
        for start in range(0, len(samples), size):
            if self._stop.is_set():
                return
            chunk = samples[start:start + size]
            self._on_level(loudness(chunk))
            output.write(chunk)
