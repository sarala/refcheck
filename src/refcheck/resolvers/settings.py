"""Resolution thresholds, weights and API limits, loaded from config/resolution.toml."""

import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field


class Weights(BaseModel):
    title: float
    first_author: float
    year: float
    venue: float
    volume_pages: float


class ScoringConfig(BaseModel):
    weights: Weights
    accept: float = Field(ge=0, le=1)
    floor: float = Field(ge=0, le=1)
    min_margin: float = Field(ge=0, le=1)
    doi_verify: float = Field(ge=0, le=1)
    year_scores: list[float]
    notice_prefixes: list[str]
    notice_penalty: float = Field(ge=0, le=1)
    type_priors: dict[str, float] = Field(default_factory=dict)


class CandidatesConfig(BaseModel):
    per_source: int = Field(gt=0, le=20)


class CrossrefLimits(BaseModel):
    lookup_rps: float = Field(gt=0)
    query_rps: float = Field(gt=0)
    concurrency: int = Field(gt=0)


class CrossrefConfig(BaseModel):
    base_url: str
    timeout_seconds: float
    max_retries: int
    cache_ttl_seconds: int
    polite: CrossrefLimits
    public: CrossrefLimits


class OpenAlexConfig(BaseModel):
    base_url: str
    timeout_seconds: float
    max_retries: int
    cache_ttl_seconds: int
    rps: float = Field(gt=0)
    concurrency: int = Field(gt=0)
    max_searches_per_job: int = Field(ge=0)
    search_cost_usd: float = Field(ge=0)


class DoiOrgConfig(BaseModel):
    base_url: str
    timeout_seconds: float
    max_retries: int
    cache_ttl_seconds: int
    rps: float = Field(gt=0)
    concurrency: int = Field(gt=0)


class ResolutionConfig(BaseModel):
    scoring: ScoringConfig
    candidates: CandidatesConfig
    crossref: CrossrefConfig
    openalex: OpenAlexConfig
    doi_org: DoiOrgConfig


@lru_cache
def load_resolution_config(config_dir: str = "config") -> ResolutionConfig:
    with (Path(config_dir) / "resolution.toml").open("rb") as f:
        return ResolutionConfig.model_validate(tomllib.load(f))
