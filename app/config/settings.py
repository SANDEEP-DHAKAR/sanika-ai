"""Settings from environment variables and .env, validated on startup.

Order of priority: real environment variable, then .env, then the default.
Secrets are not settings. They are handled by app/security/secrets.py.
"""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config.paths import PROJECT_ROOT, AppPaths, default_base_dir
from app.core.errors import StartupError

PREFIX = "SANIKA_"


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    backup_keep: int = Field(default=7, ge=1, le=60)
    data_dir: Path | None = None

    tidb_host: str = ""
    tidb_port: int = Field(default=4000, ge=1, le=65535)
    tidb_user: str = ""
    # Used as an SQL identifier, so only safe characters are allowed.
    tidb_database: str = Field(default="sanika_ai", pattern=r"^[A-Za-z0-9_]{1,64}$")

    @property
    def cloud_configured(self) -> bool:
        return bool(self.tidb_host and self.tidb_user)

    @property
    def paths(self) -> AppPaths:
        return AppPaths(self.data_dir or default_base_dir())


def load_settings(
    env_file: Path | None = None, environ: Mapping[str, str] | None = None
) -> Settings:
    env_file = env_file or default_base_dir() / ".env"
    environ = os.environ if environ is None else environ
    merged = {**dotenv_values(env_file), **environ}

    values: dict[str, str] = {}
    for field in Settings.model_fields:
        value = merged.get(PREFIX + field.upper())
        if value is not None and value.strip():
            values[field] = value.strip()
    if "log_level" in values:
        values["log_level"] = values["log_level"].upper()
    # A relative folder would otherwise depend on where the app was started.
    if "data_dir" in values:
        values["data_dir"] = str(PROJECT_ROOT / values["data_dir"])

    try:
        return Settings(**values)
    except ValidationError as exc:
        problems = "; ".join(
            f"{PREFIX}{str(e['loc'][0]).upper()}: {e['msg']}" for e in exc.errors()
        )
        raise StartupError(f"Invalid setting in .env. {problems}") from None
