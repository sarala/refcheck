"""Service limits and retention, loaded from config/service.toml."""

import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field


class LimitsConfig(BaseModel):
    checks_per_day: int = Field(ge=0)
    checks_per_month: int = Field(ge=0)
    demo_per_ip_per_day: int = Field(ge=0)
    max_pages: int = Field(ge=1)


class RetentionConfig(BaseModel):
    days: int = Field(ge=1)
    stale_after_minutes: int = Field(ge=1)


class TasksConfig(BaseModel):
    check_attempts: int = Field(ge=1)
    webhook_attempts: int = Field(ge=1)


class WebhookConfig(BaseModel):
    timeout_seconds: float = Field(gt=0)


class ServiceConfig(BaseModel):
    limits: LimitsConfig
    retention: RetentionConfig
    tasks: TasksConfig
    webhook: WebhookConfig


@lru_cache
def load_service_config(config_dir: str = "config") -> ServiceConfig:
    with (Path(config_dir) / "service.toml").open("rb") as f:
        return ServiceConfig.model_validate(tomllib.load(f))
