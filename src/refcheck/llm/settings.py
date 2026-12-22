"""LLM settings, loaded from config/llm.toml."""

import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field, model_validator


class ModelConfig(BaseModel):
    id: str
    api_key_env: str
    input_usd_per_mtok: float = Field(ge=0)
    output_usd_per_mtok: float = Field(ge=0)
    rpm: float = Field(gt=0)
    reasoning_effort: str | None = None

    def cost_usd(self, input_tokens: int, output_tokens: int) -> float:
        return (
            input_tokens * self.input_usd_per_mtok + output_tokens * self.output_usd_per_mtok
        ) / 1_000_000


class RequestConfig(BaseModel):
    timeout_seconds: float = Field(gt=0)
    max_output_tokens: int = Field(ge=1)
    retries: int = Field(ge=0)
    cache_ttl_seconds: int = Field(ge=0)
    max_consecutive_rate_limits: int = Field(ge=1)


class LimitsConfig(BaseModel):
    max_calls_per_job: int = Field(ge=0)
    max_field_chars: int = Field(ge=100)


class ModuleConfig(BaseModel):
    version: str
    program: str = ""


class ModulesConfig(BaseModel):
    citation_context: ModuleConfig
    reference_relevance: ModuleConfig
    reference_match: ModuleConfig


class ReviewConfig(BaseModel):
    max_contexts_per_reference: int = Field(ge=1)
    max_relevance_per_flag: int = Field(ge=1)
    unrelated_share: float = Field(ge=0, le=1)
    match_candidates: int = Field(ge=1)


class LLMConfig(BaseModel):
    version: str
    default_model: str
    models: dict[str, ModelConfig]
    request: RequestConfig
    limits: LimitsConfig
    modules: ModulesConfig
    review: ReviewConfig

    @model_validator(mode="after")
    def _default_exists(self) -> "LLMConfig":
        if self.default_model not in self.models:
            raise ValueError(f"default_model {self.default_model!r} is not in [models]")
        return self


@lru_cache
def load_llm_config(config_dir: str = "config") -> LLMConfig:
    with (Path(config_dir) / "llm.toml").open("rb") as f:
        return LLMConfig.model_validate(tomllib.load(f))
