from datetime import date

import pytest

from refcheck.checks.c1_retractions import check_retractions
from refcheck.checks.c2_unresolved import check_unresolved
from refcheck.checks.c3_self_citation import check_self_citation
from refcheck.checks.c4_concentration import check_concentration
from refcheck.checks.c5_author_history import check_author_history
from refcheck.checks.models import Severity
from refcheck.checks.run import run_checks
from refcheck.checks.settings import ChecksConfig, load_checks_config
from refcheck.enrichment.models import (
    AuthorMatch,
    AuthorRetraction,
    Notice,
    NoticeSource,
    NoticeType,
)
from refcheck.resolvers.models import (
    Candidate,
    Features,
    MatchStatus,
    Method,
    ResolvedReference,
    ScoredCandidate,
    Source,
)
from tests.unit.checks.factories import inputs, manuscript, raw, work


@pytest.fixture(scope="module")
def cfg() -> ChecksConfig:
    return load_checks_config("config")


def _retraction(source: NoticeSource, when: date, **kw: object) -> Notice:
    return Notice(type=NoticeType.RETRACTION, source=source, date=when, notice_doi="10.1/n", **kw)


# C1


def test_c1_retracted_before_manuscript_is_high(cfg: ChecksConfig) -> None:
    w = work(
        3,
        notices=[
            _retraction(NoticeSource.CROSSREF_PUBLISHER, date(2010, 2, 6)),
            _retraction(
                NoticeSource.RETRACTION_WATCH,
                date(2010, 2, 6),
                record_id="4036",
                reasons=["Falsification/Fabrication of Data"],
            ),
        ],
        openalex_is_retracted=True,
    )
    [flag] = check_retractions(inputs(5, {3: w}), cfg.c1)
    assert (flag.check_id, flag.code, flag.severity) == ("C1", "retracted_reference", Severity.HIGH)
    assert flag.reference_idx == 3
    assert flag.confidence == 0.95  # three sources agree: resolution confidence unchanged
    urls = [e.url for e in flag.evidence]
    assert "https://doi.org/10.1000/ref3" in urls
    assert "https://doi.org/10.1/n" in urls
    assert "https://openalex.org/W3" in urls
    assert any("Retraction Watch record 4036: Falsification" in e.label for e in flag.evidence)
    assert flag.details["sources"] == ["OpenAlex", "Retraction Watch", "publisher (Crossref)"]


def test_c1_retracted_after_manuscript_is_review(cfg: ChecksConfig) -> None:
    w = work(0, notices=[_retraction(NoticeSource.CROSSREF_PUBLISHER, date(2024, 1, 1))])
    [flag] = check_retractions(inputs(2, {0: w}), cfg.c1)
    assert flag.severity == Severity.REVIEW
    assert flag.details["after_manuscript"] is True
    assert flag.confidence == round(0.95 * cfg.c1.single_source_factor, 3)


def test_c1_openalex_only_is_discounted(cfg: ChecksConfig) -> None:
    [flag] = check_retractions(inputs(2, {1: work(1, openalex_is_retracted=True)}), cfg.c1)
    assert flag.severity == Severity.HIGH  # no date: assumed to predate the manuscript
    assert flag.confidence == round(0.95 * cfg.c1.openalex_only_factor, 3)


def test_c1_concern_and_correction(cfg: ChecksConfig) -> None:
    concern = Notice(type=NoticeType.EXPRESSION_OF_CONCERN, source=NoticeSource.RETRACTION_WATCH)
    correction = Notice(type=NoticeType.CORRECTION, source=NoticeSource.CROSSREF_PUBLISHER)
    flags = check_retractions(
        inputs(3, {0: work(0, notices=[concern]), 1: work(1, notices=[correction])}), cfg.c1
    )
    assert [(f.code, f.severity) for f in flags] == [
        ("expression_of_concern", Severity.REVIEW),
        ("corrected_reference", Severity.INFO),
    ]


def test_c1_clean_references_have_no_flags(cfg: ChecksConfig) -> None:
    assert check_retractions(inputs(10), cfg.c1) == []


# C2


def _cand(
    doi: str, title: str, score: float, via: Method, title_feature: float | None
) -> ScoredCandidate:
    return ScoredCandidate(
        candidate=Candidate(sources=[Source.CROSSREF], doi=doi, title=title),
        features=Features(title=title_feature),
        score=score,
        via=via,
    )


def _c2(ref_kw: dict[str, object], res: ResolvedReference, cfg: ChecksConfig) -> list:
    inp = inputs(1)
    inp.references = [raw(0, **ref_kw)]
    inp.resolved = [res]
    return check_unresolved(inp, cfg.c2)


def test_c2_unresolved_article_is_review_with_candidates(cfg: ChecksConfig) -> None:
    res = ResolvedReference(
        idx=0,
        status=MatchStatus.UNRESOLVED,
        method=Method.SEARCH,
        confidence=0.4,
        candidates=[_cand("10.1/a", "Something close", 0.4, Method.SEARCH, 0.5)],
        decision_path=["search: 1 crossref + 0 openalex -> 1 candidates", "decision: unresolved"],
    )
    [flag] = _c2({}, res, cfg)
    assert (flag.code, flag.severity, flag.confidence) == (
        "unresolved_reference",
        Severity.REVIEW,
        0.6,
    )
    assert flag.evidence[0].url == "https://doi.org/10.1/a"


def test_c2_web_page_is_info(cfg: ChecksConfig) -> None:
    res = ResolvedReference(idx=0, status=MatchStatus.UNRESOLVED, method=Method.NONE, confidence=0)
    [flag] = _c2({"venue": None}, res, cfg)
    assert flag.severity == Severity.INFO


def _unindexed(registered: bool | None, matched: bool) -> ResolvedReference:
    """A reference whose DOI is in neither index, with doi.org's answer."""
    return ResolvedReference(
        idx=0,
        status=MatchStatus.MATCHED if matched else MatchStatus.UNRESOLVED,
        method=Method.SEARCH,
        doi="10.1/right" if matched else None,
        doi_registered=registered,
        confidence=0.9 if matched else 0.2,
        decision_path=["doi: identifier not found"],
    )


@pytest.mark.parametrize(
    ("registered", "matched", "code", "severity", "words"),
    [
        (False, False, "fabricated_doi", Severity.HIGH, "not registered at doi.org, and no match"),
        (False, True, "doi_not_registered", Severity.REVIEW, "not registered at doi.org."),
        (True, False, "unindexed_doi", Severity.INFO, "which exists, but"),
        (True, True, "unindexed_doi", Severity.INFO, "which exists, but"),
        (None, False, "unverified_doi", Severity.INFO, "could not be checked"),
        (None, True, "unverified_doi", Severity.INFO, "could not be checked"),
    ],
)
def test_c2_doi_in_neither_index_follows_doi_org(
    cfg: ChecksConfig,
    registered: bool | None,
    matched: bool,
    code: str,
    severity: Severity,
    words: str,
) -> None:
    [flag] = _c2({"doi": "10.1234/fake.2020.1"}, _unindexed(registered, matched), cfg)
    assert (flag.code, flag.severity) == (code, severity)
    assert words in flag.summary


def test_c2_matched_reference_with_failed_index_lookup_has_no_flag(cfg: ChecksConfig) -> None:
    res = _unindexed(None, matched=True)
    res.decision_path = ["doi: lookup failed"]
    assert _c2({"doi": "10.1234/x"}, res, cfg) == []


def test_c2_doi_of_another_work(cfg: ChecksConfig) -> None:
    wrong = _cand("10.1/other", "An unrelated paper", 0.3, Method.DOI, 0.1)
    res = ResolvedReference(
        idx=0,
        status=MatchStatus.MATCHED,
        method=Method.SEARCH,
        doi="10.1/right",
        confidence=0.9,
        candidates=[_cand("10.1/right", "Right", 0.9, Method.SEARCH, 1.0), wrong],
        decision_path=["doi: found, metadata disagrees (score 0.3)", "decision: matched"],
    )
    [flag] = _c2({"doi": "10.1/other"}, res, cfg)
    assert (flag.code, flag.severity) == ("doi_mismatch", Severity.REVIEW)
    assert {e.url for e in flag.evidence} >= {
        "https://doi.org/10.1/other",
        "https://doi.org/10.1/right",
    }


def test_c2_verified_or_garbled_doi_is_not_a_mismatch(cfg: ChecksConfig) -> None:
    ok = ResolvedReference(
        idx=0,
        status=MatchStatus.MATCHED,
        method=Method.DOI,
        doi="10.5281/zenodo.2",
        confidence=0.9,
        decision_path=["doi: found, metadata agrees (score 0.8)"],
    )
    assert _c2({"doi": "10.5281/zenodo.1"}, ok, cfg) == []
    garbled = ResolvedReference(
        idx=0,
        status=MatchStatus.UNRESOLVED,
        method=Method.SEARCH,
        confidence=0.3,
        candidates=[_cand("10.1/x", "Real title", 0.3, Method.DOI, 0.2)],
        decision_path=["doi: found, metadata disagrees (score 0.3)", "decision: unresolved"],
    )
    [flag] = _c2(
        {"doi": "10.1/x", "title": None, "raw_text": "Capri, Italy: ACM; 2012."}, garbled, cfg
    )
    assert (flag.code, flag.severity) == ("incomplete_reference", Severity.INFO)
    # Percent-escaped DOI from PDF extraction, found by search under the decoded DOI.
    encoded = ok.model_copy(update={"method": Method.SEARCH, "doi": "10.1/a_b"})
    encoded.decision_path = ["doi: identifier not found", "decision: matched"]
    assert _c2({"doi": "10.1/a%5fb"}, encoded, cfg) == []


# C3


def test_c3_self_citation_by_author_id(cfg: ChecksConfig) -> None:
    self_cited = {i: work(i, authors=[("Ivan Heibi", "A1"), ("X Y", "A9")]) for i in range(4)}
    result = check_self_citation(inputs(12, self_cited), cfg.c3)
    [flag] = result.flags
    assert (flag.check_id, flag.severity) == ("C3", Severity.REVIEW)
    assert result.metrics["self_citation_share"] == round(4 / 12, 4)
    assert flag.confidence == cfg.c3.id_match_confidence
    assert flag.details["matched_by_id"] == 4


def test_c3_same_name_different_id_is_not_self_citation(cfg: ChecksConfig) -> None:
    namesake = {i: work(i, authors=[("Ivan Heibi", "A777")]) for i in range(6)}
    result = check_self_citation(inputs(12, namesake), cfg.c3)
    assert result.flags == []
    assert result.metrics["self_citation_refs"] == 0


def test_c3_name_fallback_without_ids(cfg: ChecksConfig) -> None:
    profile = manuscript()
    for a in profile.authors:
        a.openalex_id = None
    inp = inputs(10, profile=profile)
    inp.enrichment.works = []
    for i in range(6):
        inp.references[i].authors[0].surname = "Peroni"
        inp.references[i].authors[0].forenames = ["S"]
    [flag] = check_self_citation(inp, cfg.c3).flags
    assert flag.severity == Severity.HIGH
    assert flag.confidence == cfg.c3.name_match_confidence


def test_c3_below_threshold_or_too_few_refs(cfg: ChecksConfig) -> None:
    one = {0: work(0, authors=[("Ivan Heibi", "A1")])}
    assert check_self_citation(inputs(12, one), cfg.c3).flags == []
    assert check_self_citation(inputs(3, one), cfg.c3).flags == []


# C4


def test_c4_journal_stacking_off_topic_is_high(cfg: ChecksConfig) -> None:
    stacked = {
        i: work(i, venue_id="S9", venue_name="Journal of Unrelated Things", field_id="99")
        for i in range(6)
    }
    result = check_concentration(inputs(12, stacked), cfg.c4)
    [flag] = [f for f in result.flags if f.code == "journal_concentration"]
    assert flag.severity == Severity.HIGH
    assert "Journal of Unrelated Things" in flag.summary
    assert flag.details["off_topic"] is True
    assert result.metrics["journal_max_share"] == 0.5


def test_c4_on_topic_own_journal_is_review(cfg: ChecksConfig) -> None:
    stacked = {i: work(i, venue_id="S1", venue_name="Own Journal") for i in range(5)}
    [flag] = check_concentration(inputs(12, stacked), cfg.c4).flags
    assert flag.severity == Severity.REVIEW
    assert "own journal" in flag.explanation


def test_c4_single_author_and_group(cfg: ChecksConfig) -> None:
    hub = {
        i: work(i, authors=[("Hub Author", "A500"), (f"Other {i}", f"A{600 + i}")])
        for i in range(8)
    }
    result = check_concentration(inputs(12, hub), cfg.c4)
    codes = {f.code for f in result.flags}
    assert codes == {"author_concentration", "author_group_concentration"}
    assert result.metrics["author_max_share"] == round(8 / 12, 4)


def test_c4_manuscript_authors_do_not_count_as_concentration(cfg: ChecksConfig) -> None:
    own = {i: work(i, authors=[("Ivan Heibi", "A1")]) for i in range(8)}
    assert check_concentration(inputs(12, own), cfg.c4).flags == []


def test_c4_clean_list(cfg: ChecksConfig) -> None:
    assert check_concentration(inputs(30), cfg.c4).flags == []


# C5


def test_c5_id_match_is_review_and_name_match_is_info(cfg: ChecksConfig) -> None:
    inp = inputs(1)
    inp.enrichment.author_retractions = [
        AuthorRetraction(
            author_idx=0,
            match=AuthorMatch.OPENALEX_AUTHOR_ID,
            work_doi="10.1/r1",
            work_title="Retracted 1",
            retraction_date=date(2020, 1, 1),
        ),
        AuthorRetraction(author_idx=0, match=AuthorMatch.OPENALEX_AUTHOR_ID, work_doi="10.1/r2"),
        AuthorRetraction(
            author_idx=1,
            match=AuthorMatch.NAME_ONLY,
            work_doi="10.1/r3",
            record_id="123",
            matched_name="Silvio S Peroni",
        ),
    ]
    inp.enrichment.author_retractions.append(
        AuthorRetraction(
            author_idx=1,
            match=AuthorMatch.NAME_AND_COAUTHOR,
            work_doi="10.1/r4",
            matched_name="Silvio Peroni",
            coauthors=["Ivan Heibi"],
        )
    )
    by_id, by_coauthor, by_name = check_author_history(inp, cfg.c5)
    assert (by_coauthor.code, by_coauthor.severity) == (
        "author_retractions_name_and_coauthor",
        Severity.REVIEW,
    )
    assert "Ivan Heibi" in by_coauthor.summary
    assert (by_id.code, by_id.severity, by_id.author_idx) == (
        "author_retractions",
        Severity.REVIEW,
        0,
    )
    assert "2 retracted works" in by_id.summary
    assert by_id.evidence[0].url == "https://openalex.org/A1"
    assert (by_name.code, by_name.severity) == ("author_retractions_name_only", Severity.INFO)
    assert by_name.confidence == cfg.c5.name_match_confidence
    assert "not confirmed" in by_name.summary


def test_run_checks_sorts_by_severity(cfg: ChecksConfig) -> None:
    w = work(1, notices=[_retraction(NoticeSource.RETRACTION_WATCH, date(2001, 1, 1))])
    inp = inputs(3, {1: w})
    inp.resolved[2] = ResolvedReference(
        idx=2, status=MatchStatus.AMBIGUOUS, method=Method.SEARCH, confidence=0.7
    )
    result = run_checks(inp, cfg)
    assert [f.severity for f in result.flags] == [Severity.HIGH, Severity.INFO]
    assert "self_citation_share" in result.metrics


def test_c2_title_only_disagreement_is_not_a_mismatch(cfg: ChecksConfig) -> None:
    # Title-less styles (e.g. chemistry): the parsed "title" is the journal abbreviation.
    record = ScoredCandidate(
        candidate=Candidate(sources=[Source.CROSSREF], doi="10.1021/x", title="A real title"),
        features=Features(title=0.1, first_author=1.0, year=1.0, volume_pages=1.0),
        score=0.57,
        via=Method.DOI,
    )
    res = ResolvedReference(
        idx=0,
        status=MatchStatus.AMBIGUOUS,
        method=Method.SEARCH,
        confidence=0.57,
        candidates=[record],
        decision_path=["doi: found, metadata disagrees (score 0.57)", "decision: ambiguous"],
    )
    [flag] = _c2({"doi": "10.1021/x", "title": "Chem. Rev."}, res, cfg)
    assert (flag.code, flag.severity) == ("incomplete_reference", Severity.INFO)
