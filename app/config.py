"""Settings, read from environment variables (or a local .env file). No secrets live in the repo."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import MutableMapping

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


def parse_env_file(text: str) -> dict[str, str]:
    """KEY=value lines from a .env file. Blank lines and # comments are skipped; an optional
    `export ` prefix and surrounding quotes are removed."""
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def load_env_file(path: Path, environ: MutableMapping[str, str] = os.environ) -> None:
    """Fill in variables from .env that aren't already set: the caller's environment wins."""
    if path.is_file():
        for key, value in parse_env_file(path.read_text()).items():
            environ.setdefault(key, value)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str
    tenants_file: Path = ROOT / "seed" / "tenants.json"
    log_level: str = "INFO"
    build_workers: int = 2
    db_pool_size: int = 10
    db_connect_timeout_seconds: float = 10
    # Superseded clean tables are dropped only after this long, so a reader that has just
    # looked up the old table can still finish reading it.
    superseded_grace_seconds: int = 600


@lru_cache
def get_settings() -> Settings:
    return Settings()
