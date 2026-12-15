"""Settings, read from environment variables (or a local .env file). No secrets live in the repo."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str
    tenants_file: Path = ROOT / "seed" / "tenants.json"
    log_level: str = "INFO"
    build_workers: int = 2
    db_pool_size: int = 10
    # Superseded clean tables are dropped only after this long, so a reader that has just
    # looked up the old table can still finish reading it.
    superseded_grace_seconds: int = 600


@lru_cache
def get_settings() -> Settings:
    return Settings()
