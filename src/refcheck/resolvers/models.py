"""Typed output of the resolve_references stage."""

from enum import StrEnum

from pydantic import BaseModel, Field


class Source(StrEnum):
    CROSSREF = "crossref"
    OPENALEX = "openalex"


class Method(StrEnum):
    DOI = "doi"
    PMID = "pmid"
    PMCID = "pmcid"
    ARXIV = "arxiv"
    SEARCH = "search"
    NONE = "none"


class MatchStatus(StrEnum):
    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    UNRESOLVED = "unresolved"


class Candidate(BaseModel):
    """A bibliographic record from Crossref or OpenAlex, in one common shape."""

    sources: list[Source]
    doi: str | None = None
    openalex_id: str | None = None
    title: str | None = None
    author_surnames: list[str] = Field(default_factory=list)
    year: int | None = None
    venues: list[str] = Field(default_factory=list)
    volume: str | None = None
    first_page: str | None = None
    work_type: str | None = None

    @property
    def key(self) -> str:
        return f"doi:{self.doi}" if self.doi else f"openalex:{self.openalex_id}"


class Features(BaseModel):
    """Per-feature similarity in [0, 1]; None when either side lacks the field."""

    title: float | None = None
    first_author: float | None = None
    year: float | None = None
    venue: float | None = None
    volume_pages: float | None = None
    type_prior: float = 1.0


class ScoredCandidate(BaseModel):
    candidate: Candidate
    features: Features
    score: float
    via: Method


class Adjudication(BaseModel):
    """Verdict of an adjudicator on an ambiguous reference."""

    available: bool = True
    choice: int | None = None  # position in the candidates it was given
    rationale: str = ""


class ResolvedReference(BaseModel):
    idx: int
    status: MatchStatus
    method: Method
    doi: str | None = None
    openalex_id: str | None = None
    # doi.org's answer for a DOI that Crossref and OpenAlex lack. None: no answer or not asked.
    doi_registered: bool | None = None
    confidence: float
    candidates: list[ScoredCandidate] = Field(default_factory=list)
    decision_path: list[str] = Field(default_factory=list)


class ResolutionStats(BaseModel):
    total: int = 0
    matched: int = 0
    ambiguous: int = 0
    unresolved: int = 0
    openalex_searches: int = 0
    openalex_budget_exhausted: bool = False
    # Network calls and cache hits keyed by "source.kind", e.g. "crossref.search".
    api_calls: dict[str, int] = Field(default_factory=dict)
    cache_hits: dict[str, int] = Field(default_factory=dict)
    api_errors: dict[str, int] = Field(default_factory=dict)
    # Paid-price equivalent of the OpenAlex searches made (cache hits are free).
    openalex_cost_usd: float = 0.0
