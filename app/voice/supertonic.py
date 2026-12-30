"""The natural offline voice: Supertonic 3 by Supertone, run with ONNX Runtime.

Model licence: BigScience Open RAIL-M. The steps follow Supertone's MIT-licensed example code.
"""

import json
import re
import unicodedata
from pathlib import Path

import numpy as np
import onnxruntime as ort

from app.voice.audio import Audio

RATE = 44_100
LATENT_SAMPLES = 512 * 6  # sound samples per step of the model's internal form
LATENT_SIZE = 24 * 6
MODELS = ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")
_REPLACE = str.maketrans({"–": "-", "—": "-", "“": '"', "”": '"', "‘": "'", "’": "'", "।": ".",
                          "॥": ".", "_": " ", "[": " ", "]": " ", "|": " ", "/": " ", "#": " ",
                          "@": " at "})


class Supertonic:
    def __init__(self, folder: Path, threads: int = 4) -> None:
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        self._duration, self._text, self._vector, self._vocoder = (
            ort.InferenceSession(str(folder / "onnx" / f"{name}.onnx"), options,
                                 providers=["CPUExecutionProvider"]) for name in MODELS)
        self._ids = json.loads((folder / "onnx" / "unicode_indexer.json").read_text("utf-8"))
        self._styles_dir = folder / "voice_styles"
        self._styles: dict[str, tuple[np.ndarray, np.ndarray]] = {}

    def _style(self, voice: str) -> tuple[np.ndarray, np.ndarray]:
        if voice not in self._styles:
            data = json.loads((self._styles_dir / f"{voice}.json").read_text("utf-8"))
            self._styles[voice] = tuple(
                np.array(data[k]["data"], np.float32).reshape(data[k]["dims"])
                for k in ("style_ttl", "style_dp"))
        return self._styles[voice]

    def _encode(self, text: str, language: str) -> np.ndarray:
        text = " ".join(unicodedata.normalize("NFKD", text.translate(_REPLACE)).split())
        text = re.sub(r" ([,.!?;:])", r"\1", text)
        if text[-1:] not in tuple(".!?;:,"):
            text += "."
        codes = [ord(c) for c in f"<{language}>{text}</{language}>"]
        ids = [self._ids[c] for c in codes if c < len(self._ids) and self._ids[c] >= 0]
        return np.array([ids], np.int64)

    def speak(self, text: str, voice: str, speed: float, language: str, steps: int = 8) -> Audio:
        speed = min(2.0, max(0.7, speed))  # outside this the model slurs
        style, style_duration = self._style(voice)
        ids = self._encode(text, language)
        text_mask = np.ones((1, 1, ids.shape[1]), np.float32)
        seconds = self._duration.run(None, {
            "text_ids": ids, "style_dp": style_duration, "text_mask": text_mask})[0] / speed
        encoded = self._text.run(None, {
            "text_ids": ids, "style_ttl": style, "text_mask": text_mask})[0]
        samples = int(seconds.max() * RATE)
        length = max(1, -(-samples // LATENT_SAMPLES))
        latent = np.random.default_rng(7).standard_normal((1, LATENT_SIZE, length), np.float32)
        for step in range(steps):
            latent = self._vector.run(None, {
                "noisy_latent": latent, "text_emb": encoded, "style_ttl": style,
                "text_mask": text_mask, "latent_mask": np.ones((1, 1, length), np.float32),
                "current_step": np.array([step], np.float32),
                "total_step": np.array([steps], np.float32)})[0]
        wave = self._vocoder.run(None, {"latent": latent})[0].reshape(-1)[:samples]
        return Audio((np.clip(wave, -1, 1) * 32767).astype(np.int16), RATE)
