import asyncio

import pytest

from refcheck.parsing.models import PersonName, RawReference
from refcheck.resolvers.http import ApiError
from refcheck.resolvers.linker import MAX_STORED_CANDIDATES, ReferenceLinker, merge
from refcheck.resolvers.models import Adjudication, Candidate, MatchStatus, Method, Source
from refcheck.resolvers.openalex import OpenAlexBudgetExceeded
from refcheck.resolvers.settings import ResolutionConfig, load_resolution_config

TITLE = "Fraud: retracted articles are still being cited"
RECORD = Candidate(
    sources=[Source.CROSSREF],
    doi="10.1038/35042753",
    title=TITLE,
    author_surnames=["Campanario"],
    year=2000,
    venues=["Nature"],
    volume="408",
    first_page="288",
)
OTHER = Candidate(
    sources=[Source.CROSSREF],
    doi="10.1000/other",
    title="An unrelated study of protein folding",
    author_surnames=["Smith"],
    year=2015,
)


def _ref(**kw: object) -> RawReference:
    base: dict[str, object] = {
        "idx": 0,
        "title": TITLE,
        "venue": "Nature",
        "authors": [PersonName(forenames=["J"], surname="Campanario")],
        "year": 2000,
        "volume": "408",
        "first_page": "288",
    }
    return RawReference.model_validate(base | kw)


class FakeCrossref:
    def __init__(
        self, by_doi: dict[str, Candidate] | None = None, found: list[Candidate] | None = None
    ) -> None:
        self.by_doi = by_doi or {}
        self.found = found or []
        self.fail_search = False

    async def lookup_doi(self, doi: str) -> Candidate | None:
        return self.by_doi.get(doi)

    async def search(self, query: str, rows: int) -> list[Candidate]:
        if self.fail_search:
            raise ApiError("down")
        return self.found[:rows]


class FakeOpenAlex:
    def __init__(
        self, by_id: dict[str, Candidate] | None = None, found: list[Candidate] | None = None
    ) -> None:
        self.by_id = by_id or {}
        self.found = found or []
        self.searches_used = 0
        self.searches_left = 100

    async def lookup(self, id_kind: str, value: str) -> Candidate | None:
        return self.by_id.get(f"{id_kind}:{value}")

    async def search(self, query: str, per_page: int) -> list[Candidate]:
        if self.searches_left <= 0:
            raise OpenAlexBudgetExceeded
        self.searches_left -= 1
        self.searches_used += 1
        return self.found[:per_page]


class FakeDoiOrg:
    """`answer` is the reply for every DOI; None stands for an outage."""

    def __init__(self, answer: bool | None = False) -> None:
        self.answer = answer
        self.asked: list[str] = []

    async def is_registered(self, doi: str) -> bool:
        self.asked.append(doi)
        if self.answer is None:
            raise ApiError("down")
        return self.answer


@pytest.fixture
def cfg() -> ResolutionConfig:
    return load_resolution_config("config")


def _oa(cand: Candidate, wid: str = "W1") -> Candidate:
    return cand.model_copy(update={"sources": [Source.OPENALEX], "openalex_id": wid})


def test_record_of_a_wrong_doi_survives_the_candidate_limit(cfg: ResolutionConfig) -> None:
    config = cfg.model_copy(deep=True)
    config.candidates.per_source = 20
    found = [RECORD.model_copy(update={"doi": f"10.1000/{i}"}) for i in range(15)]
    crossref = FakeCrossref(by_doi={"10.1000/other": OTHER}, found=found)
    linker = ReferenceLinker(crossref, FakeOpenAlex(), FakeDoiOrg(), config)
    r = asyncio.run(linker.resolve(_ref(doi="10.1000/other")))
    assert len(r.candidates) == MAX_STORED_CANDIDATES + 1
    assert [c.candidate.doi for c in r.candidates if c.via == Method.DOI] == ["10.1000/other"]


def test_verified_doi_fills_openalex_id(cfg: ResolutionConfig) -> None:
    linker = ReferenceLinker(
        FakeCrossref(by_doi={RECORD.doi or "": RECORD}),
        FakeOpenAlex(by_id={"doi:10.1038/35042753": _oa(RECORD)}),
        FakeDoiOrg(),
        cfg,
    )
    r = asyncio.run(linker.resolve(_ref(doi="10.1038/35042753")))
    assert (r.status, r.method, r.openalex_id) == (MatchStatus.MATCHED, Method.DOI, "W1")
    assert r.confidence == 1.0


def test_doi_falls_back_to_openalex_for_non_crossref_dois(cfg: ResolutionConfig) -> None:
    linker = ReferenceLinker(
        FakeCrossref(), FakeOpenAlex(by_id={"doi:10.1038/35042753": _oa(RECORD)}), FakeDoiOrg(), cfg
    )
    r = asyncio.run(linker.resolve(_ref(doi="10.1038/35042753")))
    assert (r.status, r.method) == (MatchStatus.MATCHED, Method.DOI)


@pytest.mark.parametrize(
    ("answer", "step"),
    [
        (False, "doi.org: not registered"),
        (True, "doi.org: registered"),
        (None, "doi.org: lookup failed"),
    ],
)
@pytest.mark.parametrize("found", [[], [RECORD]])
def test_doi_in_neither_index_is_looked_up_at_doi_org(
    cfg: ResolutionConfig, found: list[Candidate], answer: bool | None, step: str
) -> None:
    doi_org = FakeDoiOrg(answer)
    linker = ReferenceLinker(FakeCrossref(found=found), FakeOpenAlex(), doi_org, cfg)
    r = asyncio.run(linker.resolve(_ref(doi="https://doi.org/10.1234/ABC")))
    assert doi_org.asked == ["10.1234/abc"]
    assert r.doi_registered is answer
    assert r.decision_path[:2] == ["doi: identifier not found", step]
    assert r.status == (MatchStatus.MATCHED if found else MatchStatus.UNRESOLVED)


def test_doi_org_answer_is_kept_when_another_identifier_matches(cfg: ResolutionConfig) -> None:
    oa = FakeOpenAlex(by_id={"pmid:11099018": _oa(RECORD)})
    linker = ReferenceLinker(FakeCrossref(), oa, FakeDoiOrg(False), cfg)
    r = asyncio.run(linker.resolve(_ref(doi="10.1234/abc", pmid="11099018")))
    assert (r.method, r.doi_registered) == (Method.PMID, False)


def test_doi_org_is_not_asked_about_indexed_dois(cfg: ResolutionConfig) -> None:
    doi_org = FakeDoiOrg()
    crossref = FakeCrossref(by_doi={RECORD.doi or "": RECORD, "10.1000/other": OTHER})
    linker = ReferenceLinker(crossref, FakeOpenAlex(), doi_org, cfg)
    for doi in (RECORD.doi, "10.1000/other", None):
        assert asyncio.run(linker.resolve(_ref(doi=doi))).doi_registered is None
    assert doi_org.asked == []


def test_contradicted_doi_is_not_trusted(cfg: ResolutionConfig) -> None:
    linker = ReferenceLinker(
        FakeCrossref(by_doi={"10.1000/other": OTHER}, found=[RECORD]),
        FakeOpenAlex(),
        FakeDoiOrg(),
        cfg,
    )
    r = asyncio.run(linker.resolve(_ref(doi="10.1000/other")))
    assert (r.status, r.method, r.doi) == (MatchStatus.MATCHED, Method.SEARCH, RECORD.doi)
    assert r.decision_path[0].startswith("doi: found, metadata disagrees")
    assert {c.candidate.doi for c in r.candidates} == {RECORD.doi, OTHER.doi}


def test_pmid_and_arxiv_lookups(cfg: ResolutionConfig) -> None:
    oa = FakeOpenAlex(
        by_id={"pmid:11099018": _oa(RECORD), "doi:10.48550/arxiv.2101.00001": _oa(RECORD, "W2")}
    )
    linker = ReferenceLinker(FakeCrossref(), oa, FakeDoiOrg(), cfg)
    assert asyncio.run(linker.resolve(_ref(pmid="11099018"))).method == Method.PMID
    r = asyncio.run(linker.resolve(_ref(arxiv_id="arXiv:2101.00001")))
    assert (r.method, r.openalex_id) == (Method.ARXIV, "W2")


def test_search_merges_sources_by_doi(cfg: ResolutionConfig) -> None:
    linker = ReferenceLinker(
        FakeCrossref(found=[RECORD]), FakeOpenAlex(found=[_oa(RECORD)]), FakeDoiOrg(), cfg
    )
    r = asyncio.run(linker.resolve(_ref()))
    assert r.status == MatchStatus.MATCHED
    assert len(r.candidates) == 1
    assert r.candidates[0].candidate.sources == [Source.CROSSREF, Source.OPENALEX]
    assert r.openalex_id == "W1"


def test_two_near_identical_candidates_are_ambiguous(cfg: ResolutionConfig) -> None:
    twin = RECORD.model_copy(update={"doi": "10.1038/twin"})
    linker = ReferenceLinker(FakeCrossref(found=[RECORD, twin]), FakeOpenAlex(), FakeDoiOrg(), cfg)
    r = asyncio.run(linker.resolve(_ref()))
    assert r.status == MatchStatus.AMBIGUOUS and r.doi is None
    assert "margin" in r.decision_path[-1]


def test_title_only_match_is_ambiguous(cfg: ResolutionConfig) -> None:
    bare = Candidate(sources=[Source.CROSSREF], doi="10.1038/35042753", title=TITLE)
    linker = ReferenceLinker(FakeCrossref(found=[bare]), FakeOpenAlex(), FakeDoiOrg(), cfg)
    r = asyncio.run(linker.resolve(RawReference(idx=0, title=TITLE)))
    assert r.status == MatchStatus.AMBIGUOUS


def test_low_scores_are_unresolved(cfg: ResolutionConfig) -> None:
    linker = ReferenceLinker(FakeCrossref(found=[OTHER]), FakeOpenAlex(), FakeDoiOrg(), cfg)
    r = asyncio.run(linker.resolve(_ref()))
    assert (r.status, r.doi) == (MatchStatus.UNRESOLVED, None)
    assert r.confidence < cfg.scoring.floor


def test_reference_without_title_or_text_skips_search(cfg: ResolutionConfig) -> None:
    linker = ReferenceLinker(FakeCrossref(found=[RECORD]), FakeOpenAlex(), FakeDoiOrg(), cfg)
    r = asyncio.run(linker.resolve(RawReference(idx=0, year=2000)))
    assert (r.status, r.method) == (MatchStatus.UNRESOLVED, Method.NONE)
    assert "skipped" in r.decision_path[0]


def test_budget_and_failures_degrade_gracefully(cfg: ResolutionConfig) -> None:
    crossref = FakeCrossref(found=[RECORD])
    openalex = FakeOpenAlex(found=[_oa(RECORD)])
    openalex.searches_left = 1
    linker = ReferenceLinker(crossref, openalex, FakeDoiOrg(), cfg)
    results, stats = asyncio.run(linker.resolve_all([_ref(idx=0), _ref(idx=1)]))
    assert stats.openalex_budget_exhausted and stats.openalex_searches == 1
    assert all(r.status == MatchStatus.MATCHED for r in results)

    crossref.fail_search = True
    r = asyncio.run(linker.resolve(_ref()))
    assert "search: crossref failed" in r.decision_path


def test_merge_keeps_openalex_only_records_separate() -> None:
    no_doi = Candidate(sources=[Source.OPENALEX], openalex_id="W9", title="x")
    merged = merge([RECORD, _oa(RECORD), no_doi])
    assert [c.key for c in merged] == ["doi:10.1038/35042753", "openalex:W9"]


def test_doi_less_duplicate_is_not_a_rival(cfg: ResolutionConfig) -> None:
    retracted = RECORD.model_copy(update={"title": "RETRACTED: " + TITLE})
    duplicate = Candidate(
        sources=[Source.OPENALEX],
        openalex_id="W7",
        title=TITLE,
        author_surnames=["Campanario"],
        year=2000,
        venues=["Nature"],
    )
    linker = ReferenceLinker(
        FakeCrossref(found=[retracted]), FakeOpenAlex(found=[duplicate]), FakeDoiOrg(), cfg
    )
    r = asyncio.run(linker.resolve(_ref()))
    assert (r.status, r.doi) == (MatchStatus.MATCHED, RECORD.doi)
    assert r.candidates[0].features.title == 1.0


class FakeAdjudicator:
    max_candidates = 2

    def __init__(self, verdict: Adjudication) -> None:
        self.verdict = verdict
        self.offered: list[list[str]] = []

    async def pick(self, ref: RawReference, candidates: list[Candidate]) -> Adjudication:
        self.offered.append([c.key for c in candidates])
        return self.verdict


@pytest.mark.parametrize(
    ("verdict", "doi", "step"),
    [
        (Adjudication(choice=1), "10.1000/twin", "adjudication: matched doi:10.1000/twin"),
        (Adjudication(choice=None), None, "adjudication: none of the candidates"),
        (Adjudication(available=False), None, "adjudication: unavailable"),
    ],
)
def test_adjudicator_settles_ambiguous_references(
    cfg: ResolutionConfig, verdict: Adjudication, doi: str | None, step: str
) -> None:
    twin = RECORD.model_copy(update={"doi": "10.1000/twin"})
    judge = FakeAdjudicator(verdict)
    linker = ReferenceLinker(
        FakeCrossref(found=[RECORD, twin]), FakeOpenAlex(), FakeDoiOrg(), cfg, adjudicator=judge
    )
    r = asyncio.run(linker.resolve(_ref()))
    assert judge.offered == [["doi:10.1038/35042753", "doi:10.1000/twin"]]
    assert r.doi == doi
    assert r.status == (MatchStatus.MATCHED if doi else MatchStatus.AMBIGUOUS)
    assert any(p.startswith(step) for p in r.decision_path)


def test_adjudicator_is_not_asked_about_clear_matches(cfg: ResolutionConfig) -> None:
    judge = FakeAdjudicator(Adjudication(choice=None))
    linker = ReferenceLinker(
        FakeCrossref(found=[RECORD]), FakeOpenAlex(), FakeDoiOrg(), cfg, adjudicator=judge
    )
    assert asyncio.run(linker.resolve(_ref())).status == MatchStatus.MATCHED
    assert judge.offered == []
