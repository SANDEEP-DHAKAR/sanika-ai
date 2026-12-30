"""Removes secrets from text before it reaches a log file."""

import re

MASK = "[REDACTED]"

_PATTERNS = [
    # Well-known API key shapes: OpenAI, Tavily, Google, Groq, Hugging Face, GitHub.
    (re.compile(r"\b(?:sk[-_]|tvly-|AIza|gsk_|hf_|gh[pousr]_)[A-Za-z0-9_\-]{8,}"), MASK),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=\-]{8,}"), r"\1" + MASK),
    # user:password@host inside a URL.
    (re.compile(r"(://[^\s:/@]+:)[^\s@]+(@)"), r"\1" + MASK + r"\2"),
    # password=..., "api_key": "...", token: ...
    (
        re.compile(
            r"(?i)([\w-]*(?:password|passwd|api[_-]?key|secret|token)[\"']?\s*[=:]\s*)"
            r"(\"[^\"]*\"|'[^']*'|[^\s,;}]+)"
        ),
        r"\1" + MASK,
    ),
]


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
