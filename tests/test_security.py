import logging

import pytest

from app.core.errors import SanikaError
from app.security.redaction import redact
from app.security.secrets import OPENAI_API_KEY, TIDB_PASSWORD, SecretStore
from app.utils.logging_setup import setup_logging

FAKE = "abcDEF1234567890xyz"


@pytest.mark.parametrize("text", [
    f"key sk-{FAKE}", f"Authorization: Bearer {FAKE}", f"password={FAKE}",
    f'{{"api_key": "{FAKE}"}}', f"TIDB_PASSWORD: {FAKE}", f"mysql://root:{FAKE}@host:4000/db",
])
def test_redacts_secrets(text):
    assert FAKE not in redact(text)


def test_leaves_normal_text_alone():
    text = "Sandeep ne 3 files kholi: नमस्ते http://localhost:11434/api"
    assert redact(text) == text


def test_log_file_and_tracebacks_are_redacted(tmp_path):
    file = setup_logging(tmp_path, console=False)
    try:
        raise ValueError(f"password={FAKE}")
    except ValueError:
        logging.getLogger("t").exception("नमस्ते sk-%s", FAKE)
    content = file.read_text(encoding="utf-8")
    assert "ValueError" in content and "नमस्ते" in content
    assert FAKE not in content


def test_secret_store_round_trip():
    store = SecretStore()
    assert store.get(TIDB_PASSWORD) is None
    store.set(TIDB_PASSWORD, f"  {FAKE}\n")
    value = store.get(TIDB_PASSWORD)
    assert value.get_secret_value() == FAKE
    assert FAKE not in repr(value)
    assert store.delete(TIDB_PASSWORD)
    assert not store.delete(TIDB_PASSWORD)


def test_secret_rules(monkeypatch):
    store = SecretStore()
    with pytest.raises(SanikaError):
        store.set(TIDB_PASSWORD, "  ")
    with pytest.raises(SanikaError):
        store.get("SOMETHING_ELSE")
    monkeypatch.setenv(OPENAI_API_KEY, FAKE)
    assert store.get(OPENAI_API_KEY).get_secret_value() == FAKE
