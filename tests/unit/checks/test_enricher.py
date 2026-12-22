import asyncio
from pathlib import Path
from typing import Any

from refcheck.checks.settings import load_checks_config
from refcheck.enrichment.enricher import Enricher, crossref_notices, match_authors
from refcheck.enrichment.models import (
    AuthorMatch,
    AuthorMethod,
    NoticeSource,
    NoticeType,
    WorkAuthor,
)
from refcheck.parsing.models import ManuscriptAuthor, ParsedManuscript, PersonName
from refcheck.resolvers.http import ApiError
from refcheck.resolvers.models import Candidate, MatchStatus, Method, ResolvedReference, Source
from refcheck.resolvers.retraction_watch import MemoryRetractionIndex

SAMPLE = Path(__file__).parents[2] / "fixtures" / "retraction_watch_sample.csv"
WAKEFIELD = "10.1016/s0140-6736(97)11096-0"
MS_DOI = "10.1371/journal.pone.0270872"


def _oa_work(wid: str, doi: str, authors: list[tuple[str, str]], **kw: Any) -> dict[str, Any]:
    return {
        "id": f"https://openalex.org/{wid}",
        "doi": f"https://doi.org/{doi}",
        "title": f"Title of {wid}",
        "publication_year": 2020,
        "publication_date": "2022-07-19",
        "authorships": [
            {"author": {"id": f"https://openalex.org/{aid}", "display_name": name, "orcid": None}}
            for name, aid in authors
        ],
        "primary_location": {"source": {"id": "https://openalex.org/S1", "display_name": "J1"}},
        "primary_topic": {"field": {"id": "https://openalex.org/fields/33", "display_name": "SS"}},
        "is_retracted": False,
    } | kw


class FakeCrossref:
    def __init__(self, records: dict[str, dict[str, Any]]) -> None:
        self.records = records

    async def lookup_record(self, doi: str) -> dict[str, Any] | None:
        if doi == "10.1/broken":
            raise ApiError("down")
        return self.records.get(doi)


class FakeOpenAlex:
    def __init__(self, works: dict[str, dict[str, Any]], retracted: list[dict[str, Any]]) -> None:
        self.works = works
        self.retracted = retracted
        self.searched: list[str] = []

    async def work(self, id_kind: str, value: str) -> dict[str, Any] | None:
        return self.works.get(f"{id_kind}:{value}")

    async def search(self, query: str, per_page: int) -> list[Candidate]:
        self.searched.append(query)
        return [Candidate(sources=[Source.OPENALEX], openalex_id="W100", title="A protocol for X")]

    async def retracted_works_by_authors(self, author_ids: list[str]) -> list[dict[str, Any]]:
        return [w for w in self.retracted if any(a in str(w) for a in author_ids)]


def _matched(idx: int, doi: str, wid: str) -> ResolvedReference:
    return ResolvedReference(
        idx=idx,
        status=MatchStatus.MATCHED,
        method=Method.SEARCH,
        doi=doi,
        openalex_id=wid,
        confidence=0.95,
    )


def _enricher(oa: FakeOpenAlex, cr: FakeCrossref) -> Enricher:
    with SAMPLE.open(encoding="utf-8", newline="") as f:
        from refcheck.resolvers.retraction_watch import parse_csv

        index = MemoryRetractionIndex(parse_csv(f))
    return Enricher(cr, oa, index, load_checks_config("config"))


def _manuscript(**kw: Any) -> ParsedManuscript:
    authors = [
        ManuscriptAuthor(name=PersonName(forenames=["Ivan"], surname="Heibi")),
        ManuscriptAuthor(name=PersonName(forenames=["Andrew", "J"], surname="Wakefield")),
    ]
    return ParsedManuscript.model_validate(
        {"doi": MS_DOI, "title": "A protocol for X", "authors": authors} | kw
    )


def test_crossref_updated_by_becomes_notices() -> None:
    record = {
        "updated-by": [
            {
                "DOI": "10.1/N",
                "type": "retraction",
                "source": "retraction-watch",
                "updated": {"date-parts": [[2010, 2, 6]]},
                "record-id": "4036",
            },
            {
                "DOI": "10.1/c",
                "type": "erratum",
                "source": "publisher",
                "updated": {"date-parts": [[2011]]},
            },
        ]
    }
    first, second = crossref_notices(record)
    assert (first.type, first.source, first.notice_doi, first.record_id) == (
        NoticeType.RETRACTION,
        NoticeSource.CROSSREF_RETRACTION_WATCH,
        "10.1/n",
        "4036",
    )
    assert first.date is not None and first.date.isoformat() == "2010-02-06"
    assert (second.type, second.source, str(second.date)) == (
        NoticeType.CORRECTION,
        NoticeSource.CROSSREF_PUBLISHER,
        "2011-01-01",
    )


def test_match_authors_by_full_name_then_initial() -> None:
    parsed = [
        ManuscriptAuthor(name=PersonName(forenames=["S"], surname="Peroni")),
        ManuscriptAuthor(name=PersonName(forenames=["Ivan"], surname="Heibi")),
        ManuscriptAuthor(name=PersonName(forenames=["Nobody"], surname="Else")),
    ]
    record = [
        WorkAuthor(name="Ivan Heibi", openalex_id="A1"),
        WorkAuthor(name="Silvio Peroni", openalex_id="A2"),
    ]
    peroni, heibi, other = match_authors(parsed, record)
    assert (peroni.openalex_id, peroni.confidence) == ("A2", 0.85)
    assert (heibi.openalex_id, heibi.confidence) == ("A1", 0.95)
    assert (other.openalex_id, other.method) == (None, AuthorMethod.NAME_ONLY)
    # No parsed authors: the record's authorships are used.
    assert [a.openalex_id for a in match_authors([], record)] == ["A1", "A2"]


def test_enrich_collects_notices_authors_and_retractions() -> None:
    oa = FakeOpenAlex(
        works={
            f"doi:{MS_DOI}": _oa_work(
                "W1", MS_DOI, [("Ivan Heibi", "A1"), ("Andrew J. Wakefield", "A7")]
            ),
            "openalex:W2": _oa_work(
                "W2", WAKEFIELD, [("A. J. Wakefield", "A7")], is_retracted=True
            ),
        },
        retracted=[_oa_work("W2", WAKEFIELD, [("A. J. Wakefield", "A7")], is_retracted=True)],
    )
    cr = FakeCrossref(
        {
            WAKEFIELD: {
                "title": ["Ileal"],
                "updated-by": [
                    {
                        "DOI": "10.1016/S0140-6736(10)60175-4",
                        "type": "retraction",
                        "source": "publisher",
                        "updated": {"date-parts": [[2010, 2, 6]]},
                    },
                ],
            }
        }
    )
    resolved = [
        _matched(0, WAKEFIELD, "W2"),
        _matched(1, "10.1/broken", "W404"),
        ResolvedReference(idx=2, status=MatchStatus.UNRESOLVED, method=Method.NONE, confidence=0),
    ]
    result = asyncio.run(_enricher(oa, cr).enrich(_manuscript(), resolved))

    ms = result.manuscript
    assert (ms.openalex_id, ms.field_id, str(ms.publication_date)) == ("W1", "33", "2022-07-19")
    assert [a.openalex_id for a in ms.authors] == ["A1", "A7"]

    wakefield = result.work_for(0)
    assert wakefield is not None and wakefield.openalex_is_retracted
    sources = sorted(n.source.value for n in wakefield.notices)
    assert sources == ["crossref_publisher", "retraction_watch", "retraction_watch"]
    rw = [n for n in wakefield.notices if n.record_id == "4036"]
    assert rw and "Manipulation of Results" in rw[0].reasons
    broken = result.work_for(1)
    assert broken is not None and broken.notices == []
    assert result.work_for(2) is None

    by_id = [r for r in result.author_retractions if r.match == AuthorMatch.OPENALEX_AUTHOR_ID]
    assert [(r.author_idx, r.work_doi, str(r.retraction_date)) for r in by_id] == [
        (1, WAKEFIELD, "2010-02-06")
    ]
    # The same work found by name is not repeated as a name-only match.
    assert not [r for r in result.author_retractions if r.match == AuthorMatch.NAME_ONLY]


def test_name_only_retractions_when_author_has_no_id() -> None:
    oa = FakeOpenAlex(works={}, retracted=[])
    manuscript = _manuscript(doi=None)
    result = asyncio.run(_enricher(oa, FakeCrossref({})).enrich(manuscript, []))
    assert oa.searched == ["A protocol for X"]  # title fallback when there is no DOI
    name_only = result.author_retractions
    assert {(r.author_idx, r.match, r.record_id) for r in name_only} == {
        (1, AuthorMatch.NAME_ONLY, "4036")  # the correction record 17269 is not a retraction
    }
    assert name_only[0].matched_name == "Andrew J Wakefield"


def test_name_match_needs_a_coauthor_when_the_author_has_an_id() -> None:
    authors = [("Andrew J Wakefield", "A7"), ("Simon Harry Murch", "A8"), ("Ivan Heibi", "A1")]
    oa = FakeOpenAlex(works={f"doi:{MS_DOI}": _oa_work("W1", MS_DOI, authors)}, retracted=[])
    result = asyncio.run(_enricher(oa, FakeCrossref({})).enrich(_manuscript(authors=[]), []))
    matches = {(r.author_idx, r.match, r.record_id) for r in result.author_retractions}
    assert matches == {
        (0, AuthorMatch.NAME_AND_COAUTHOR, "4036"),
        (1, AuthorMatch.NAME_AND_COAUTHOR, "4036"),
    }
    assert result.author_retractions[0].coauthors == ["Simon Harry Murch"]

    # Alone, an author with an OpenAlex id gets no name-only matches.
    oa.works[f"doi:{MS_DOI}"] = _oa_work("W1", MS_DOI, authors[:1])
    result = asyncio.run(_enricher(oa, FakeCrossref({})).enrich(_manuscript(authors=[]), []))
    assert result.author_retractions == []
