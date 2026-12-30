"""Turns a streaming Markdown reply into sentences that sound right when spoken."""

import re
import unicodedata

FENCE = "```"
# A sentence ends at . ! ? or the Hindi danda followed by space, or at a new line.
# A full stop after a digit does not count, because of lists such as "1. ".
_END = re.compile(r"(?:(?<!\d)\.|[!?।॥])[\"')*_]*(?=\s)|\n")
_CLEANUP = (
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),  # images
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),  # links
    (re.compile(r"https?://\S+"), "link"),
    (re.compile(r"^\s*\|?[\s:|\-]+\|?\s*$"), ""),  # table rulers
    (re.compile(r"^\s*(?:#+|>|[-*+])\s+"), ""),  # headings, quotes, bullets
    (re.compile(r"\|"), ", "),
    (re.compile(r"[*`~#]|(?<!\w)_|_(?!\w)"), ""),
)
DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def speakable(text: str) -> str:
    """Plain words only. Empty if there is nothing to say."""
    for pattern, replacement in _CLEANUP:
        text = pattern.sub(replacement, text)
    # Drops emoji and similar symbols.
    text = "".join(c for c in text if unicodedata.category(c) not in ("So", "Sk", "Cs")
                   and c not in "\ufe0f\u20e3")
    text = " ".join(text.split()).strip(" ,")
    return text if any(c.isalnum() for c in text) else ""


def is_hindi(text: str) -> bool:
    return bool(DEVANAGARI.search(text))


class SentenceReader:
    """Feed text as it arrives and receive complete sentences. Code blocks are skipped."""

    def __init__(self) -> None:
        self._rest = ""
        self._in_code = False

    def feed(self, text: str) -> list[str]:
        self._rest += text
        return self._take(final=False)

    def finish(self) -> list[str]:
        return self._take(final=True)

    def _take(self, final: bool) -> list[str]:
        sentences: list[str] = []
        while self._rest:
            fence = self._rest.find(FENCE)
            if self._in_code:
                if fence < 0:
                    # Keep the end, in case it is the start of the closing fence.
                    self._rest = "" if final else self._rest[-2:]
                    break
                self._rest, self._in_code = self._rest[fence + 3:], False
                continue
            end = _END.search(self._rest)
            if fence >= 0 and (end is None or fence < end.start()):
                piece, self._rest = self._rest[:fence], self._rest[fence + 3:]
                self._in_code = True
            elif end is not None:
                piece, self._rest = self._rest[:end.end()], self._rest[end.end():]
            elif final:
                piece, self._rest = self._rest, ""
            else:
                break
            if spoken := speakable(piece):
                sentences.append(spoken)
        return sentences
