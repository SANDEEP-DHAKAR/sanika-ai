import os

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.config.settings import Settings
from app.core.context import AppContext
from app.security.secrets import KNOWN_SECRETS
from app.utils.logging_setup import close_logging


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.items = {}

    def get_password(self, service, username):
        return self.items.get((service, username))

    def set_password(self, service, username, password):
        self.items[(service, username)] = password

    def delete_password(self, service, username):
        if self.items.pop((service, username), None) is None:
            raise PasswordDeleteError(username)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    """Tests never touch the real Credential Manager, .env values or logs."""
    previous = keyring.get_keyring()
    keyring.set_keyring(MemoryKeyring())
    for name in list(os.environ):
        if name.startswith("SANIKA_") or name in KNOWN_SECRETS:
            monkeypatch.delenv(name)
    # No test may use the real microphone or speakers.
    from app.voice.service import VoiceService
    from tests.fake_audio import FakeMicrophone, FakeOutput

    monkeypatch.setattr(VoiceService, "open_microphone", lambda _self: FakeMicrophone())
    monkeypatch.setattr(VoiceService, "open_output", lambda _self, rate: FakeOutput(rate))
    yield
    keyring.set_keyring(previous)
    close_logging()


@pytest.fixture
def settings(tmp_path):
    s = Settings(data_dir=tmp_path)
    s.paths.create()
    return s


@pytest.fixture
def ctx(settings):
    context = AppContext(settings)
    yield context
    context.close()


@pytest.fixture(scope="session")
def qt():
    from PySide6.QtWidgets import QApplication

    from app.ui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    return app


@pytest.fixture
def fake_ai():
    from tests.fake_ai import FakeAI

    server = FakeAI()
    yield server
    server.close()


@pytest.fixture
def online(ctx, fake_ai):
    """The app set up to use the fake server."""
    from app.services.preferences import AIPreferences, Provider

    AIPreferences(provider=Provider.CUSTOM, base_url=fake_ai.url, model="m1").save(ctx.db)
    return fake_ai
