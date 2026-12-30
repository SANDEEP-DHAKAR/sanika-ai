"""User preferences edited in the app and kept in the settings table."""

import logging
from enum import Enum
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.database.local import LocalDatabase

log = logging.getLogger(__name__)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class Provider(str, Enum):
    GROQ = "groq"
    OPENAI = "openai"
    OLLAMA = "ollama"
    CUSTOM = "custom"


PROVIDER_URLS = {
    Provider.GROQ: "https://api.groq.com/openai/v1",
    Provider.OPENAI: "https://api.openai.com/v1",
    Provider.OLLAMA: "http://localhost:11434/v1",
    Provider.CUSTOM: "",
}

# Checked on 22 Dec 2026: Groq's strongest model with a free plan, and OpenAI's lowest-cost one.
DEFAULT_MODELS = {Provider.GROQ: "openai/gpt-oss-120b",
                  Provider.OPENAI: "gpt-6-luna", Provider.OLLAMA: "",
                  Provider.CUSTOM: ""}
# These keys are only ever sent to these hosts.
KEY_HOSTS = {Provider.GROQ: "api.groq.com", Provider.OPENAI: "api.openai.com"}


class _Preferences(BaseModel):
    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    @classmethod
    def key(cls) -> str:
        raise NotImplementedError

    @classmethod
    def load(cls, db: LocalDatabase) -> Self:
        stored = db.get_setting(cls.key())
        if stored is None:
            return cls()
        try:
            return cls.model_validate(stored)
        except ValidationError:
            log.warning("Stored preferences '%s' were invalid. Using defaults.", cls.key())
            return cls()

    def save(self, db: LocalDatabase) -> None:
        db.set_setting(self.key(), self.model_dump(mode="json"))
        db.log_action(f"settings.{self.key()}", "saved")


class AIPreferences(_Preferences):
    provider: Provider = Provider.GROQ
    base_url: str = PROVIDER_URLS[Provider.GROQ]
    model: str = Field(default=DEFAULT_MODELS[Provider.GROQ], max_length=200)
    # How long the model may think before answering. Sent to OpenAI and Groq only.
    thinking: Literal["none", "low", "medium", "high"] = "low"
    language: Literal["auto", "hindi", "hinglish", "english"] = "auto"
    context_messages: int = Field(default=20, ge=2, le=100)

    @classmethod
    def key(cls) -> str:
        return "preferences.ai"

    @field_validator("base_url")
    @classmethod
    def _safe_url(cls, value: str) -> str:
        """The API key is sent here, so plain http is allowed only on this PC."""
        try:
            parts = urlsplit(value)
            host = parts.hostname
            _ = parts.port  # raises ValueError when it is not a valid port
        except ValueError:
            raise ValueError("The address is not valid.") from None
        if not host or parts.scheme not in ("http", "https"):
            raise ValueError("The address must start with https://")
        if parts.scheme == "http" and host not in LOCAL_HOSTS:
            raise ValueError("Use https:// for any server that is not on this PC.")
        if parts.username or parts.password:
            raise ValueError("Do not put a password in the address.")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _key_stays_with_its_service(self) -> Self:
        host = urlsplit(self.base_url).hostname or ""
        expected = KEY_HOSTS.get(self.provider)
        if expected and host != expected and not host.endswith("." + expected):
            raise ValueError("For another server, choose \"Other OpenAI-compatible service\".")
        return self


class SyncPreferences(_Preferences):
    chats: bool = False  # chats and memories are private, so they leave this PC only if Sandeep agrees

    @classmethod
    def key(cls) -> str:
        return "preferences.sync"


NATURAL_VOICES = ("F1", "F2", "F3", "F4", "F5")


class VoicePreferences(_Preferences):
    natural_voice: Literal["", "F1", "F2", "F3", "F4", "F5"] = "F3"  # empty means basic voices
    voice_id: str = Field(default="", max_length=300)  # empty means automatic
    speed_percent: int = Field(default=100, ge=50, le=200)
    volume_percent: int = Field(default=90, ge=0, le=100)
    speak_replies: Literal["voice", "always", "never"] = "voice"  # voice: only if asked by voice
    microphone_allowed: bool = False
    continuous: bool = True  # after a reply, listen again until the user ends it

    @classmethod
    def key(cls) -> str:
        return "preferences.voice"


class MemoryPreferences(_Preferences):
    enabled: bool = True
    ask_first: bool = True  # sensitive things are always asked

    @classmethod
    def key(cls) -> str:
        return "preferences.memory"


class PermissionPreferences(_Preferences):
    """What Sanika may do on this PC. Kept on this PC only, so the cloud can never widen it."""

    actions: bool = True  # each action still asks, unless listed below
    web: bool = True
    folders: tuple[str, ...] = ()
    apps: tuple[str, ...] = ()  # open without asking
    sites: tuple[str, ...] = ()  # open without asking

    @classmethod
    def key(cls) -> str:
        return "permissions"

    @classmethod
    def load(cls, db: LocalDatabase) -> Self:
        stored = db.get_state(cls.key())
        try:
            return cls.model_validate_json(stored) if stored else cls()
        except ValidationError:
            log.warning("Stored permissions were invalid. Everything is asked again.")
            return cls(actions=False, web=False)

    def save(self, db: LocalDatabase) -> None:
        db.set_state(self.key(), self.model_dump_json())
        db.log_action("settings.permissions", "saved")

    def change(self, db: LocalDatabase, **values: object) -> Self:
        changed = self.model_copy(update=values)
        changed.save(db)
        return changed


def first_problem(exc: ValidationError) -> str:
    return exc.errors()[0]["msg"].removeprefix("Value error, ")
