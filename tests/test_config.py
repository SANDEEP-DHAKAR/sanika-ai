import pytest

from app.config.settings import load_settings
from app.core.errors import StartupError


def test_defaults_without_env_file(tmp_path):
    s = load_settings(tmp_path / "missing", {})
    assert s.log_level == "INFO"
    assert not s.cloud_configured


def test_environment_beats_env_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text("SANIKA_LOG_LEVEL=debug\nSANIKA_BACKUP_KEEP=3\n")
    s = load_settings(env, {"SANIKA_BACKUP_KEEP": "9"})
    assert (s.log_level, s.backup_keep) == ("DEBUG", 9)


@pytest.mark.parametrize("name,value", [
    ("SANIKA_BACKUP_KEEP", "zero"),
    ("SANIKA_LOG_LEVEL", "LOUD"),
    ("SANIKA_TIDB_DATABASE", "x`; DROP DATABASE y"),
])
def test_bad_values_name_the_setting(tmp_path, name, value):
    with pytest.raises(StartupError, match=name):
        load_settings(tmp_path / "missing", {name: value})
