"""Stage 7: assemble the report JSON from the stage outputs."""

from collections import Counter
from datetime import UTC, date, datetime

from pydantic import BaseModel, Field

from refcheck.checks.models import CheckResult, Flag
from refcheck.enrichment.models import Enrichment
from refcheck.parsing.models import RawReference
from refcheck.resolvers.models import ResolutionStats, ResolvedReference


class ReportAuthor(BaseModel):
    name: str
    openalex_id: str | None = None
    orcid: str | None = None
    method: str


class ReportManuscript(BaseModel):
    title: str | None = None
    doi: str | None = None
    openalex_id: str | None = None
    publication_date: date | None = None
    field: str | None = None
    authors: list[ReportAuthor] = Field(default_factory=list)


class ReportReference(BaseModel):
    idx: int
    number: int
    text: str | None = None
    status: str
    method: str
    doi: str | None = None
    openalex_id: str | None = None
    confidence: float
    flags: list[str] = Field(default_factory=list)


class ReportSummary(BaseModel):
    references: int
    matched: int
    ambiguous: int
    unresolved: int
    flags_by_severity: dict[str, int]
    flags_by_check: dict[str, int]


class LLMUsage(BaseModel):
    """What the LLM steps did for this report. Absent when no LLM is configured."""

    model: str
    config_version: str
    calls: int
    cache_hits: int
    failed_calls: int
    cost_usd: float  # at the paid price
    judgments: dict[str, int] = Field(default_factory=dict)


class Report(BaseModel):
    check_id: str | None = None
    generated_at: datetime
    config_version: str
    manuscript: ReportManuscript
    summary: ReportSummary
    flags: list[Flag]
    metrics: dict[str, float | int | None]
    references: list[ReportReference]
    api_calls: dict[str, int]
    api_errors: dict[str, int]
    openalex_cost_usd: float
    llm: LLMUsage | None = None


def _reference_text(ref: RawReference) -> str | None:
    if ref.raw_text:
        return ref.raw_text
    names = ", ".join(a.display for a in ref.authors[:3])
    parts = [names, ref.title, ref.venue, str(ref.year) if ref.year else None]
    return ". ".join(p for p in parts if p) or None


def _merge(a: dict[str, int], b: dict[str, int]) -> dict[str, int]:
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, 0) + v
    return dict(sorted(out.items()))


def build_report(
    references: list[RawReference],
    resolved: list[ResolvedReference],
    resolution_stats: ResolutionStats,
    enrichment: Enrichment,
    result: CheckResult,
    config_version: str,
    check_id: str | None = None,
    llm: LLMUsage | None = None,
) -> Report:
    flags_by_ref: dict[int, list[str]] = {}
    for f in result.flags:
        if f.reference_idx is not None:
            flags_by_ref.setdefault(f.reference_idx, []).append(f"{f.check_id}:{f.code}")
    raw = {r.idx: r for r in references}
    ms = enrichment.manuscript
    severity = Counter(f.severity.value for f in result.flags)
    by_check = Counter(f.check_id for f in result.flags)
    return Report(
        check_id=check_id,
        generated_at=datetime.now(UTC),
        config_version=config_version,
        manuscript=ReportManuscript(
            title=ms.title,
            doi=ms.doi,
            openalex_id=ms.openalex_id,
            publication_date=ms.publication_date,
            field=ms.field_name,
            authors=[
                ReportAuthor(
                    name=a.name, openalex_id=a.openalex_id, orcid=a.orcid, method=a.method.value
                )
                for a in ms.authors
            ],
        ),
        summary=ReportSummary(
            references=len(resolved),
            matched=resolution_stats.matched,
            ambiguous=resolution_stats.ambiguous,
            unresolved=resolution_stats.unresolved,
            flags_by_severity={s: severity.get(s, 0) for s in ("high", "review", "info")},
            flags_by_check=dict(sorted(by_check.items())),
        ),
        flags=result.flags,
        metrics=result.metrics,
        references=[
            ReportReference(
                idx=r.idx,
                number=r.idx + 1,
                text=_reference_text(raw[r.idx]) if r.idx in raw else None,
                status=r.status.value,
                method=r.method.value,
                doi=r.doi,
                openalex_id=r.openalex_id,
                confidence=r.confidence,
                flags=flags_by_ref.get(r.idx, []),
            )
            for r in resolved
        ],
        api_calls=_merge(resolution_stats.api_calls, enrichment.stats.api_calls),
        api_errors=_merge(resolution_stats.api_errors, enrichment.stats.api_errors),
        openalex_cost_usd=round(
            resolution_stats.openalex_cost_usd + enrichment.stats.openalex_cost_usd, 4
        ),
        llm=llm,
    )
