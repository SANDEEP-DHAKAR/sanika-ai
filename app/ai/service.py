"""What the rest of the app uses to talk to the AI.

The openai library takes seconds to import, so app.ai.client is imported only when needed.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from typing import TYPE_CHECKING

from pydantic import SecretStr

from app.ai.config import AIConfig
from app.ai.prompt import FREE_CONTEXT_CHARS, MAX_CONTEXT_CHARS, build_messages, shorten_results
from app.core.async_worker import AsyncWorker
from app.core.conversation import Message
from app.core.errors import AIError
from app.database.local import LocalDatabase
from app.security.secrets import CUSTOM_AI_KEY, GROQ_API_KEY, OPENAI_API_KEY, SecretStore
from app.services.preferences import PROVIDER_URLS, AIPreferences, MemoryPreferences, Provider, VoicePreferences
from app.tools.toolbox import DENIED

if TYPE_CHECKING:
    from app.ai.client import AIClient
    from app.memory.store import MemoryStore
    from app.tools.base import Tool, Turn
    from app.tools.toolbox import Toolbox

log = logging.getLogger(__name__)
# Services that turn speech into text, the free one first. Checked on 22 Dec 2026.
SPEECH_MODELS = {Provider.GROQ: "whisper-large-v3", Provider.OPENAI: "gpt-transcribe"}
SPEECH_URLS = {p: PROVIDER_URLS[p] for p in SPEECH_MODELS}
NO_SPEECH_KEY = "Voice input needs a Groq API key, which is free. Add it in AI settings."
MAX_STEPS = 10  # requests to the AI for one question
FREE_MEMORY_CHARS, MAX_MEMORY_CHARS = 1_200, 6_000
KEY_NAMES = {Provider.GROQ: GROQ_API_KEY, Provider.OPENAI: OPENAI_API_KEY, Provider.CUSTOM: CUSTOM_AI_KEY}


class AIService:
    def __init__(self, db: LocalDatabase, secrets: SecretStore) -> None:
        self._db, self._secrets = db, secrets
        self._client: AIClient | None = None
        self._speech_client: AIClient | None = None
        self.worker = AsyncWorker()
        # Replaced at start-up by the voice service.
        self.reads_naturally: Callable[[VoicePreferences], bool] = lambda _prefs: False
        self.toolbox: Toolbox | None = None
        self.memory: MemoryStore | None = None
        self._without_tools: AIConfig | None = None  # a setup whose model cannot use tools

    def _config(self, prefs: AIPreferences) -> AIConfig:
        key_name = KEY_NAMES.get(prefs.provider)
        secret = self._secrets.get(key_name) if key_name else None
        if secret is None and prefs.provider is Provider.GROQ:
            raise AIError("Add your free Groq API key in AI settings.")
        if secret is None and prefs.provider is Provider.OPENAI:
            raise AIError("Add your OpenAI API key in AI settings.")
        # The library needs some text here. Local servers ignore it.
        key = secret.get_secret_value() if secret else "not-needed"
        return AIConfig(prefs.provider, prefs.base_url, prefs.model, key, prefs.thinking)

    def problem(self) -> str | None:
        """Why the AI cannot be used, or None if it is set up. Makes no network call."""
        prefs = AIPreferences.load(self._db)
        try:
            self._config(prefs)
        except AIError as exc:
            return str(exc)
        return None if prefs.model else "Choose a model in AI settings."

    def preload(self) -> None:
        """Load the library in the background, so that the first reply is not delayed."""
        if self.problem() is None:
            import app.ai.client  # noqa: F401

    async def _get_client(self, prefs: AIPreferences) -> AIClient:
        """Reuse the connection until the settings or the key change."""
        from app.ai.client import AIClient

        config = self._config(prefs)
        if self._client is None or self._client.config != config:
            await self.close_client()
            self._client = AIClient(config)
        return self._client

    async def reply(self, history: list[Message], spoken: bool = False,
                    turn: Turn | None = None) -> AsyncIterator[str]:
        """Yield the reply. With a turn, the AI may use tools; the turn asks the user first."""
        from app.ai.client import ToolsUnsupported

        if turn:
            turn.spoken = spoken

        prefs = AIPreferences.load(self._db)
        if not prefs.model:
            raise AIError("Choose a model in AI settings.")
        client = await self._get_client(prefs)
        free = prefs.provider is Provider.GROQ
        size = FREE_CONTEXT_CHARS if free else MAX_CONTEXT_CHARS
        memories = []
        if self.memory and MemoryPreferences.load(self._db).enabled:
            memories = self.memory.relevant(history[-1].text if history else "",
                                            FREE_MEMORY_CHARS if free else MAX_MEMORY_CHARS)
        tools: list[Tool] = []
        if turn and self.toolbox and self._without_tools != client.config:
            tools = self.toolbox.available()

        def messages() -> list[dict]:
            return build_messages(history, prefs.language, prefs.context_messages, spoken, size,
                                  self._needs_hindi_script(spoken), [t.name for t in tools], memories)
        try:
            async for piece in self._steps(client, messages(), tools, turn, size):
                yield piece
        except ToolsUnsupported:
            log.info("The model cannot use tools. Continuing with chat only.")
            self._without_tools = client.config
            tools = []
            async for piece in client.stream(messages()):
                yield piece

    def _refused(self, turn: Turn) -> str:
        before = turn.acted
        if AIPreferences.load(self._db).language == "english":
            return "Okay, I did not do that." + (" The earlier steps are done." if before else "")
        if self._needs_hindi_script(turn.spoken) or AIPreferences.load(self._db).language == "hindi":
            return "ठीक है, यह मैंने नहीं किया।" + (" इससे पहले के काम हो चुके हैं।" if before else "")
        return "Theek hai, yeh maine nahi kiya." + (" Isse pehle ke kaam ho chuke hain." if before else "")

    async def _steps(self, client: AIClient, messages: list[dict], tools: list[Tool],
                     turn: Turn | None, size: int) -> AsyncIterator[str]:
        """Ask, run the tools the AI wants, and ask again with the results."""
        schemas = [t.schema() for t in tools]
        said_something = False
        for _ in range(MAX_STEPS):
            text, calls = "", []
            async for piece in client.stream(messages, schemas):
                if isinstance(piece, list):
                    calls = piece
                    continue
                if said_something and not text:
                    yield "\n\n"  # after a tool, continue in a new paragraph
                text += piece
                yield piece
            said_something = said_something or bool(text)
            if not calls:
                return
            messages.append({"role": "assistant", "content": text or None,
                             "tool_calls": [c.as_message() for c in calls]})
            for call in calls:
                result = await self.toolbox.call(call.name, call.arguments, turn)
                if result == DENIED:
                    # The real model once claimed to have done what the user refused.
                    # So the app itself ends the reply, and says what is true.
                    yield ("\n\n" if said_something else "") + self._refused(turn)
                    return
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
            shorten_results(messages, size)
        raise AIError("This needed too many steps, so I stopped. Ask for a smaller part of it.")

    def _needs_hindi_script(self, spoken: bool) -> bool:
        """The natural voice mispronounces Hindi written in Roman letters."""
        voice = VoicePreferences.load(self._db)
        aloud = voice.speak_replies == "always" or (spoken and voice.speak_replies == "voice")
        return aloud and self.reads_naturally(voice)

    def list_models(self) -> list[str]:
        """Also proves that the address and key work. Blocks, so not for the UI thread."""
        async def fetch() -> list[str]:
            return await (await self._get_client(AIPreferences.load(self._db))).models()

        return self.worker.submit(fetch()).result(timeout=20)

    def speech_service(self) -> tuple[Provider, SecretStr] | None:
        """The chosen AI service if it can hear, otherwise any other with a saved key."""
        chosen = AIPreferences.load(self._db).provider
        for provider in sorted(SPEECH_MODELS, key=lambda p: p is not chosen):
            if key := self._secrets.get(KEY_NAMES[provider]):
                return provider, key
        return None

    def transcribe(self, wav: bytes) -> str:
        """Speech to text. Blocks, so not for the UI thread."""
        async def run() -> str:
            from app.ai.client import AIClient

            service = self.speech_service()
            if service is None:
                raise AIError(NO_SPEECH_KEY)
            provider, key = service
            config = AIConfig(provider, SPEECH_URLS[provider], SPEECH_MODELS[provider],
                              key.get_secret_value())
            if self._speech_client is None or self._speech_client.config != config:
                if self._speech_client is not None:
                    await self._speech_client.close()
                self._speech_client = AIClient(config)
            return await self._speech_client.transcribe(wav)

        return self.worker.submit(run()).result(timeout=120)

    async def _close_all(self) -> None:
        await self.close_client()
        if self._speech_client is not None:
            await self._speech_client.close()

    async def close_client(self) -> None:
        if self._client is not None:
            client, self._client = self._client, None
            await client.close()

    def close(self) -> None:
        self.worker.stop(self._close_all)
