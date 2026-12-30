"""The offline voices that must be downloaded: where from, which files, and are they here?

Versions are pinned and every checksum is verified, so a changed file is never used.
"""

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import VoiceError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class VoiceFile:
    path: str
    size: int
    sha256: str


@dataclass(frozen=True)
class VoicePack:
    name: str
    url: str
    folder: str  # inside data/voices
    files: tuple[VoiceFile, ...]

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)

    @property
    def megabytes(self) -> int:
        return round(self.size / 1_000_000)

    def location(self, voices: Path) -> Path:
        return voices / self.folder

    def _has(self, voices: Path, file: VoiceFile) -> bool:
        path = self.location(voices) / file.path
        return path.is_file() and path.stat().st_size == file.size

    def is_installed(self, voices: Path) -> bool:
        return all(self._has(voices, f) for f in self.files)

    def download(self, voices: Path, progress: Callable[[int], None] = lambda _percent: None) -> None:
        """Blocks until finished. Files that are already complete are kept."""
        import httpx2

        done = 0
        try:
            with httpx2.Client(follow_redirects=True, timeout=30) as client:
                for file in self.files:
                    if not self._has(voices, file):
                        self._fetch(client, voices, file, lambda n: progress(
                            (done + n) * 100 // self.size))
                    done += file.size
        except httpx2.HTTPError as exc:
            raise VoiceError("The voice could not be downloaded. Check the internet.") from exc
        except OSError as exc:
            raise VoiceError("The voice could not be saved to disk.") from exc
        log.info("Voice installed: %s", self.name)

    def _fetch(self, client, voices: Path, file: VoiceFile, progress: Callable[[int], None]) -> None:
        target = self.location(voices) / file.path
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".partial")
        digest, received = hashlib.sha256(), 0
        try:
            with client.stream("GET", self.url + file.path) as response, partial.open("wb") as out:
                response.raise_for_status()
                for chunk in response.iter_bytes(256 * 1024):
                    received += len(chunk)
                    if received > file.size:
                        break
                    out.write(chunk)
                    digest.update(chunk)
                    progress(received)
            if digest.hexdigest() != file.sha256:
                raise VoiceError("The downloaded voice was damaged, so it was not used. Try again.")
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)


# Licence: BigScience Open RAIL-M.
NATURAL = VoicePack("Supertonic 3", (
    "https://huggingface.co/Supertone/supertonic-3/resolve/"
    "3cadd1ee6394adea1bd021217a0e650ede09a323/"), "supertonic3", (
    VoiceFile("onnx/duration_predictor.onnx", 3_700_147,
              "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
    VoiceFile("onnx/text_encoder.onnx", 36_416_150,
              "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
    VoiceFile("onnx/tts.json", 8_253,
              "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09"),
    VoiceFile("onnx/unicode_indexer.json", 277_676,
              "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f"),
    VoiceFile("onnx/vector_estimator.onnx", 256_534_781,
              "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c"),
    VoiceFile("onnx/vocoder.onnx", 101_424_195,
              "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba"),
    VoiceFile("voice_styles/F1.json", 292_046,
              "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2"),
    VoiceFile("voice_styles/F2.json", 292_423,
              "7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6"),
    VoiceFile("voice_styles/F3.json", 290_794,
              "12f6ef2573baa2defa1128069cb59f203e3ab67c92af77b42df8a0e3a2f7c6ab"),
    VoiceFile("voice_styles/F4.json", 291_808,
              "c2fa764c1225a76dfc3e2c73e8aa4f70d9ee48793860eb34c295fff01c2e032b"),
    VoiceFile("voice_styles/F5.json", 291_479,
              "45966e73316415626cf41a7d1c6f3b4c70dbc1ba2bee5c1978ef0ce33244fc8d"),
))

# Licence: CC BY-NC-SA 4.0, so personal use only.
HINDI = VoicePack("Priyamvada", (
    "https://huggingface.co/rhasspy/piper-voices/resolve/"
    "97f2183611472245675bc257b5849a85ad0e853e/hi/hi_IN/priyamvada/medium/"), "", (
    VoiceFile("hi_IN-priyamvada-medium.onnx", 63_516_050,
              "aa63bcf2cd493b55a450f280e23cf77f03afc9af7015e6e5acd43b652f166c88"),
    VoiceFile("hi_IN-priyamvada-medium.onnx.json", 4_973,
              "5efc0ccf7529f3528996d46e0fac1f969f681d44a8e55bfa6236ff8841b5d52d"),
))
