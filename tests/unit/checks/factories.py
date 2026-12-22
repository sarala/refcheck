"""Builders for check inputs in unit tests."""

from datetime import date

from refcheck.checks.models import CheckInput
from refcheck.enrichment.models import (
    AuthorMethod,
    Enrichment,
    ManuscriptProfile,
    ResolvedAuthor,
    WorkAuthor,
    WorkRecord,
)
from refcheck.parsing.models import PersonName, RawReference
from refcheck.resolvers.models import MatchStatus, Method, ResolvedReference


def manuscript(**kw: object) -> ManuscriptProfile:
    base: dict[str, object] = {
        "doi": "10.1371/journal.pone.0000001",
        "publication_date": date(2022, 7, 19),
        "field_id": "33",
        "venue_id": "S1",
        "authors": [
            ResolvedAuthor(
                idx=0,
                name="Ivan Heibi",
                forename="Ivan",
                surname="Heibi",
                openalex_id="A1",
                method=AuthorMethod.MANUSCRIPT_RECORD,
                confidence=0.95,
            ),
            ResolvedAuthor(
                idx=1,
                name="Silvio Peroni",
                forename="Silvio",
                surname="Peroni",
                openalex_id="A2",
                method=AuthorMethod.MANUSCRIPT_RECORD,
                confidence=0.95,
            ),
        ],
    }
    return ManuscriptProfile.model_validate(base | kw)


def matched(idx: int, doi: str | None = None, confidence: float = 0.95) -> ResolvedReference:
    return ResolvedReference(
        idx=idx,
        status=MatchStatus.MATCHED,
        method=Method.SEARCH,
        doi=doi or f"10.1000/ref{idx}",
        openalex_id=f"W{idx}",
        confidence=confidence,
    )


def raw(idx: int, **kw: object) -> RawReference:
    base: dict[str, object] = {
        "idx": idx,
        "title": f"A study number {idx} of something",
        "venue": "Journal of Things",
        "year": 2015,
        "authors": [PersonName(forenames=["Jane"], surname=f"Doe{idx}")],
    }
    return RawReference.model_validate(base | kw)


def work(idx: int, authors: list[tuple[str, str]] | None = None, **kw: object) -> WorkRecord:
    base: dict[str, object] = {
        "ref_idx": idx,
        "doi": f"10.1000/ref{idx}",
        "openalex_id": f"W{idx}",
        "venue_id": f"S{100 + idx}",
        "venue_name": f"Venue {idx}",
        "field_id": "33",
        "authors": [
            WorkAuthor(name=name, openalex_id=aid)
            for name, aid in (authors or [(f"Jane Doe{idx}", f"A{1000 + idx}")])
        ],
    }
    return WorkRecord.model_validate(base | kw)


def inputs(
    n: int,
    works: dict[int, WorkRecord] | None = None,
    profile: ManuscriptProfile | None = None,
) -> CheckInput:
    """`n` references, all matched, with default work records unless overridden."""
    records = {i: work(i) for i in range(n)} | (works or {})
    return CheckInput(
        references=[raw(i) for i in range(n)],
        resolved=[matched(i) for i in range(n)],
        enrichment=Enrichment(manuscript=profile or manuscript(), works=list(records.values())),
    )
