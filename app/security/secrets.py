"""Passwords and API keys, kept in Windows Credential Manager.

An environment variable with the same name works as a fallback.
"""

import logging
import os

import keyring
from keyring.errors import KeyringError, PasswordDeleteError
from pydantic import SecretStr

from app.core.errors import SanikaError

log = logging.getLogger(__name__)

SERVICE = "SANIKA_AI"
TIDB_PASSWORD = "TIDB_PASSWORD"
OPENAI_API_KEY = "OPENAI_API_KEY"
GROQ_API_KEY = "GROQ_API_KEY"
CUSTOM_AI_KEY = "CUSTOM_AI_KEY"  # separate, so no key ever goes to another service
TAVILY_API_KEY = "TAVILY_API_KEY"  # web search
KNOWN_SECRETS = (TIDB_PASSWORD, GROQ_API_KEY, OPENAI_API_KEY, CUSTOM_AI_KEY, TAVILY_API_KEY)


class SecretStore:
    def __init__(self, service: str = SERVICE) -> None:
        self._service = service

    @staticmethod
    def _check_name(name: str) -> None:
        if name not in KNOWN_SECRETS:
            raise SanikaError(f"Unknown secret '{name}'. Use: {', '.join(KNOWN_SECRETS)}")

    def get(self, name: str) -> SecretStr | None:
        self._check_name(name)
        try:
            value = keyring.get_password(self._service, name)
        except KeyringError as exc:
            log.warning("Credential Manager could not be read: %s", type(exc).__name__)
            value = None
        value = value or os.environ.get(name)
        return SecretStr(value) if value else None

    def set(self, name: str, value: str) -> None:
        self._check_name(name)
        value = value.strip()
        if not value:
            raise SanikaError("Nothing was entered, so nothing was saved.")
        try:
            keyring.set_password(self._service, name, value)
        except KeyringError as exc:
            raise SanikaError("Windows Credential Manager refused to save it.") from exc

    def delete(self, name: str) -> bool:
        """Return True if a stored value was removed."""
        self._check_name(name)
        try:
            keyring.delete_password(self._service, name)
            return True
        except PasswordDeleteError:
            return False
        except KeyringError as exc:
            raise SanikaError("Windows Credential Manager refused to delete it.") from exc
