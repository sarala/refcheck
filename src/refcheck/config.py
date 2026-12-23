"""Settings, read from environment variables (see .env.example).

Secrets are never given defaults here. In CI they come from GitHub Actions
secrets and in production from Google Secret Manager.
"""

from functools import lru_cache

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    database_url: SecretStr = SecretStr("sqlite:///./refcheck-dev.db")
    redis_url: SecretStr | None = None
    storage_dir: str = "./.storage"
    grobid_url: str | None = None
    grobid_timeout_seconds: float = Field(default=180, gt=0)
    dev_inline: bool = True
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, gt=0)
    config_dir: str = "config"
    crossref_mailto: str | None = None
    openalex_api_key: SecretStr | None = None
    # Off: rule-based checks only, no manuscript text leaves for an LLM provider.
    llm_enabled: bool = True

    # Production (DEV_INLINE=0): Cloud Tasks, Cloud Storage and service-to-service auth.
    google_cloud_project: str | None = None
    google_cloud_region: str = "us-central1"
    storage_bucket: str | None = None  # unset: STORAGE_DIR on local disk
    checks_queue: str = "refcheck-checks"
    webhooks_queue: str = "refcheck-webhooks"
    worker_url: str | None = None
    tasks_service_account: str | None = None
    grobid_auth: bool = False  # send a Google ID token to a private GROBID service
    public_base_url: str | None = None
    # Derives webhook secrets and hashes demo client addresses.
    signing_secret: SecretStr | None = None
    json_logs: bool = False
    trace_enabled: bool = False

    @model_validator(mode="after")
    def _queue_settings_present(self) -> "Settings":
        if not self.dev_inline:
            required = (
                "google_cloud_project",
                "storage_bucket",
                "worker_url",
                "tasks_service_account",
                "signing_secret",
            )
            missing = [name.upper() for name in required if not getattr(self, name)]
            if missing:
                raise ValueError(f"DEV_INLINE=0 needs {', '.join(missing)}")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
