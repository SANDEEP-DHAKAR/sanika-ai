"""Streaming chat with OpenAI or any OpenAI-compatible server, such as Ollama."""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx2
import openai

from app.ai.config import AIConfig
from app.core.errors import AIError
from app.services.preferences import Provider

log = logging.getLogger(__name__)
SPEECH_KEYWORDS = ("Sanika", "Sandeep", "Python", "React", "VS Code")
# Whisper copies the style of this text: Hindi in Devanagari mixed with English words.
WHISPER_EXAMPLE = "नमस्ते सानिका, मैं संदीप। आज Python और React सीखते हैं। Hello Sanika, how are you?"
NAMES = {Provider.GROQ: "Groq", Provider.OPENAI: "OpenAI", Provider.OLLAMA: "Ollama", Provider.CUSTOM: "The AI service"}

# Each free Groq model has its own limit, so the smaller one can help out.
FALLBACK = {"openai/gpt-oss-120b": "openai/gpt-oss-20b",
            "whisper-large-v3": "whisper-large-v3-turbo"}


@dataclass
class ToolCall:
    id: str = ""
    name: str = ""
    arguments: str = ""

    def as_message(self) -> dict:
        return {"id": self.id, "type": "function",
                "function": {"name": self.name, "arguments": self.arguments or "{}"}}


class ToolsUnsupported(Exception):
    """This model cannot use tools."""


class AIClient:
    def __init__(self, config: AIConfig) -> None:
        self.config = config
        self._send_thinking = config.provider in (Provider.OPENAI, Provider.GROQ)
        self._client = openai.AsyncOpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            # The library retries short network, rate-limit and server problems itself.
            max_retries=2,
            timeout=openai.Timeout(120, connect=10),
        )

    async def close(self) -> None:
        await self._client.close()

    async def models(self) -> list[str]:
        try:
            page = await self._client.with_options(max_retries=0, timeout=10).models.list()
        except (openai.OpenAIError, httpx2.HTTPError) as exc:
            raise explain(exc, self.config) from exc
        return sorted(m.id for m in page.data)

    async def transcribe(self, wav: bytes) -> str:
        """Speech to text. Hindi and English may be mixed."""
        if self.config.provider is Provider.GROQ:
            return await self._whisper(wav)
        try:
            result = await self._client.audio.transcriptions.create(
                model=self.config.model, file=("speech.wav", wav, "audio/wav"),
                prompt="A person talking to a desktop assistant named Sanika, in Hindi, "
                       "English or a mix of both.",
                languages=["hi", "en"], keywords=list(SPEECH_KEYWORDS), timeout=45)
        except (openai.OpenAIError, httpx2.HTTPError) as exc:
            raise explain(exc, self.config) from exc
        return result.text

    async def _whisper(self, wav: bytes, **language: str) -> str:
        try:
            try:
                result = await self._whisper_once(self.config.model, wav, 0, **language)
            except (openai.RateLimitError, openai.InternalServerError):
                backup = FALLBACK.get(self.config.model)
                if not backup:
                    raise
                log.info("%s is at its limit. Using %s.", self.config.model, backup)
                result = await self._whisper_once(backup, wav, 2, **language)
        except (openai.OpenAIError, httpx2.HTTPError) as exc:
            raise explain(exc, self.config) from exc
        heard = (getattr(result, "language", None) or "").lower()
        if not language and heard not in ("", "hindi", "english", "hi", "en"):
            # Whisper often takes spoken Hindi for Urdu and writes it in another script.
            return await self._whisper(wav, language="hi")
        return result.text

    async def _whisper_once(self, model: str, wav: bytes, retries: int, **language: str):
        return await self._client.with_options(max_retries=retries).audio.transcriptions.create(
                model=model, file=("speech.wav", wav, "audio/wav"),
                prompt=WHISPER_EXAMPLE, response_format="verbose_json", temperature=0,
                timeout=45, **language)

    async def stream(self, messages: list[dict], tools: list[dict] | None = None
                     ) -> AsyncIterator[str | list[ToolCall]]:
        """Yield the reply piece by piece, and last the tools the AI wants to use, if any.

        Raises AIError with a clear message.
        """
        for attempt in (1, 2):
            started = False
            try:
                async for piece in self._stream(messages, tools or []):
                    started = True
                    yield piece
                return
            except openai.APIError as exc:
                # The model sometimes writes a tool call wrongly. A second try usually works.
                if attempt == 1 and not started and "tool_use_failed" in f"{exc.code} {exc.body}":
                    log.info("The AI wrote an invalid tool call. Trying once more.")
                    continue
                raise explain(exc, self.config) from exc
            except (openai.OpenAIError, httpx2.HTTPError) as exc:
                raise explain(exc, self.config) from exc

    async def _stream(self, messages: list[dict], tools: list[dict]
                      ) -> AsyncIterator[str | list[ToolCall]]:
        finish = None
        calls: dict[int, ToolCall] = {}
        async with await self._open(messages, tools) as chunks:
            async for chunk in chunks:
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                finish = choice.finish_reason or finish
                text = choice.delta.content or getattr(choice.delta, "refusal", None)
                if text:
                    yield text
                for part in choice.delta.tool_calls or []:
                    call = calls.setdefault(part.index, ToolCall())
                    call.id = part.id or call.id
                    if part.function:
                        call.name += part.function.name or ""
                        call.arguments += part.function.arguments or ""
        if finish is None:
            raise AIError("The connection ended before the reply was complete.")
        if finish == "length":
            raise AIError("The reply reached the length limit. Ask me to continue.")
        if finish == "content_filter":
            raise AIError("The AI service stopped this reply because of its content rules.")
        if calls:
            yield [calls[i] for i in sorted(calls)]

    async def _open(self, messages: list[dict], tools: list[dict]):
        extra = {"tools": tools} if tools else {}
        if self.config.provider is Provider.OPENAI:
            extra["store"] = False  # do not keep the chat for OpenAI's dashboard tools
        if self._send_thinking:
            thinking = self.config.thinking
            if thinking == "none" and "gpt-oss" in self.config.model:
                thinking = "low"  # these models always think a little
            extra["reasoning_effort"] = thinking
        try:
            return await self._create(messages, extra)
        except (openai.BadRequestError, openai.NotFoundError) as exc:
            if tools and "tool_use_failed" not in str(exc) and "tool" in str(exc).lower():
                raise ToolsUnsupported from exc
            # Older models do not know this option, or not this level.
            if not self._send_thinking or "reasoning" not in str(exc):
                raise
            log.info("Model does not accept the thinking setting. Continuing without it.")
            self._send_thinking = False
            return await self._open(messages, tools)

    async def _create(self, messages: list[dict], extra: dict):
        model = self.config.model
        backup = FALLBACK.get(model) if self.config.provider is Provider.GROQ else None
        if backup:
            try:
                return await self._client.with_options(max_retries=0).chat.completions.create(
                    model=model, messages=messages, stream=True, **extra)
            except (openai.RateLimitError, openai.InternalServerError):
                log.info("%s is at its limit. Using %s for this step.", model, backup)
                model = backup
        return await self._client.chat.completions.create(
            model=model, messages=messages, stream=True, **extra)


def explain(exc: Exception, config: AIConfig) -> AIError:
    """A message that says what happened and what to do."""
    name = NAMES[config.provider]
    code = getattr(exc, "code", None)
    log.warning("AI request failed: %s, status %s, code %s",
                type(exc).__name__, getattr(exc, "status_code", "-"), code)
    match exc:
        case openai.AuthenticationError():
            text = f"{name} rejected the API key. Check it in AI settings."
        case openai.PermissionDeniedError():
            text = f"{name} does not allow this account or region to use '{config.model}'."
        case openai.NotFoundError():
            text = f"The model '{config.model}' was not found. Choose another in AI settings."
        case openai.RateLimitError() if code == "insufficient_quota":
            text = "Your OpenAI account has no API credit left. Add credit on the OpenAI billing page."
        case openai.RateLimitError() if config.provider is Provider.GROQ:
            text = ("Groq's free limit is used up for now. Wait a minute. If it still fails, "
                    "today's free questions are finished.")
        case openai.APIStatusError() if exc.status_code == 413:
            text = "That is too much text for this service at once. Shorten it or start a new chat."
        case openai.RateLimitError():
            text = f"{name} is receiving too many requests. Wait a moment and try again."
        case openai.BadRequestError() if code == "context_length_exceeded":
            text = "This conversation is too long for the model. Start a new chat."
        case openai.APITimeoutError() | httpx2.TimeoutException():
            text = f"{name} took too long to answer. Try again."
        case openai.APIConnectionError() | httpx2.TransportError():
            text = ("Ollama is not running on this PC. Start it and try again."
                    if config.provider is Provider.OLLAMA
                    else f"{name} could not be reached. Check the internet connection.")
        case openai.InternalServerError():
            text = f"{name} is having a problem right now. Try again in a little while."
        case openai.APIStatusError():
            text = f"{name} refused the request (error {exc.status_code})."
        case _:
            text = f"{name} sent a reply that could not be understood. Try again."
    return AIError(text)
