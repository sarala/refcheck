"""Check thresholds, loaded from config/checks.toml."""

import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

Share = float


class EnrichmentConfig(BaseModel):
    openalex_list_cost_usd: float = Field(ge=0)
    manuscript_title_match: float = Field(ge=0, le=1)


class C1Config(BaseModel):
    openalex_only_factor: float = Field(ge=0, le=1)
    single_source_factor: float = Field(ge=0, le=1)


class C2Config(BaseModel):
    flag_ambiguous: bool


class C3Config(BaseModel):
    min_references: int = Field(ge=1)
    review_share: Share = Field(ge=0, le=1)
    high_share: Share = Field(ge=0, le=1)
    id_match_confidence: float = Field(ge=0, le=1)
    name_match_confidence: float = Field(ge=0, le=1)


class C4Config(BaseModel):
    min_references: int = Field(ge=1)
    journal_share: Share = Field(ge=0, le=1)
    journal_min_count: int = Field(ge=1)
    author_share: Share = Field(ge=0, le=1)
    author_min_count: int = Field(ge=1)
    group_share: Share = Field(ge=0, le=1)
    group_min_count: int = Field(ge=1)
    min_topic_overlap: Share = Field(ge=0, le=1)


class C5Config(BaseModel):
    id_match_confidence: float = Field(ge=0, le=1)
    name_coauthor_confidence: float = Field(ge=0, le=1)
    name_match_confidence: float = Field(ge=0, le=1)


class ChecksConfig(BaseModel):
    version: str
    enrichment: EnrichmentConfig
    c1: C1Config
    c2: C2Config
    c3: C3Config
    c4: C4Config
    c5: C5Config


@lru_cache
def load_checks_config(config_dir: str = "config") -> ChecksConfig:
    with (Path(config_dir) / "checks.toml").open("rb") as f:
        return ChecksConfig.model_validate(tomllib.load(f))
