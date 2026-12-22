"""Settings, read from environment variables (see .env.example).

Secrets are never given defaults here. In CI they come from GitHub Actions
secrets and in production from Google Secret Manager.
"""

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    database_url: SecretStr = SecretStr("sqlite:///./refcheck-dev.db")
    redis_url: SecretStr | None = None
    storage_dir: str = "./.storage"
    grobid_url: str | None = None
    grobid_timeout_seconds: float = Field(default=120, gt=0)
    dev_inline: bool = True
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, gt=0)
    config_dir: str = "config"
    crossref_mailto: str | None = None
    openalex_api_key: SecretStr | None = None
    # Off: rule-based checks only, no manuscript text leaves for an LLM provider.
    llm_enabled: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
