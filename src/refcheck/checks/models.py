"""Flags raised by the integrity checks (SPEC section 5)."""

import html
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from refcheck.enrichment.models import Enrichment
from refcheck.parsing.models import RawReference
from refcheck.resolvers.models import ResolvedReference


class Severity(StrEnum):
    INFO = "info"
    REVIEW = "review"
    HIGH = "high"

    @property
    def rank(self) -> int:
        return {"info": 0, "review": 1, "high": 2}[self.value]

    def raised(self) -> "Severity":
        return Severity.HIGH if self is not Severity.INFO else Severity.REVIEW


class Evidence(BaseModel):
    label: str
    url: str | None = None


class Flag(BaseModel):
    check_id: str  # C1 to C5
    code: str
    severity: Severity
    confidence: float = Field(ge=0, le=1)
    summary: str
    explanation: str
    evidence: list[Evidence] = Field(default_factory=list)
    reference_idx: int | None = None
    author_idx: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class CheckInput(BaseModel):
    """Everything the checks read: parsed references, their resolution and enrichment."""

    references: list[RawReference]
    resolved: list[ResolvedReference]
    enrichment: Enrichment


class CheckResult(BaseModel):
    flags: list[Flag]
    # Measured values behind the threshold checks (shares and counts), flagged or not.
    metrics: dict[str, float | int | None] = Field(default_factory=dict)


def doi_url(doi: str) -> str:
    return f"https://doi.org/{doi}"


def openalex_url(openalex_id: str) -> str:
    return f"https://openalex.org/{openalex_id}"


def crossref_url(doi: str) -> str:
    return f"https://api.crossref.org/works/{doi}"


def work_evidence(
    doi: str | None, openalex_id: str | None, label: str = "Cited work"
) -> list[Evidence]:
    out = []
    if doi:
        out.append(Evidence(label=f"{label}: doi:{doi}", url=doi_url(doi)))
    if openalex_id:
        out.append(
            Evidence(label=f"{label} in OpenAlex: {openalex_id}", url=openalex_url(openalex_id))
        )
    return out


def clean_title(title: str | None, limit: int = 120) -> str:
    """Display form of a metadata title: entities decoded (some are double-encoded), truncated."""
    if not title:
        return "untitled"
    text = html.unescape(html.unescape(title))
    return text if len(text) <= limit else text[: limit - 1] + "…"
