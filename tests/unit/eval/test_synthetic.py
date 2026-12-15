import random

from refcheck.checks.models import CheckResult, Flag, Severity
from refcheck.enrichment.models import AuthorMethod, Enrichment, ManuscriptProfile, ResolvedAuthor
from refcheck.eval.build_synthetic import _insert, crossref_reference
from refcheck.eval.checks_eval import CaseResult, aggregate, score_case
from refcheck.eval.datasets import GoldPaper, Split, load_set
from refcheck.eval.synthetic import Injection, SyntheticCase, load_cases
from refcheck.parsing.models import RawReference


def _flag(
    check: str, code: str, idx: int | None, severity: Severity = Severity.REVIEW, **kw: object
) -> Flag:
    return Flag(
        check_id=check,
        code=code,
        severity=severity,
        confidence=0.9,
        summary="s",
        explanation="e",
        reference_idx=idx,
        **kw,
    )


def _case(kind: Injection, injected: list[int], target: str | None = None) -> SyntheticCase:
    return SyntheticCase(
        case_id="c",
        split=Split.DEV,
        injection=kind,
        base_pmcid="PMC1",
        base_count=3,
        manuscript_doi="10.1/m",
        injected=[RawReference(idx=i, title="t") for i in injected],
        target_id=target,
    )


def test_insert_and_materialize_keep_base_order() -> None:
    base = [RawReference(idx=i, title=f"base {i}") for i in range(3)]
    extra = [RawReference(idx=0, title="new a"), RawReference(idx=0, title="new b")]
    injected = _insert(random.Random(1), base, extra)  # noqa: S311
    case = _case(Injection.FABRICATED, [])
    case.injected = injected
    refs = case.references({"PMC1": GoldPaper(pmcid="PMC1", references=base)})
    assert [r.idx for r in refs] == list(range(5))
    assert [r.title for r in refs if r.title.startswith("base")] == ["base 0", "base 1", "base 2"]
    assert sorted(refs[i].title for i in case.injected_idx) == ["new a", "new b"]


def test_crossref_reference_strips_retraction_prefix_and_optional_doi() -> None:
    record = {
        "DOI": "10.1/X",
        "title": ["RETRACTED: A study"],
        "container-title": ["J"],
        "issued": {"date-parts": [[2015]]},
        "author": [{"given": "Ann B", "family": "Lee"}],
        "volume": "3",
        "page": "10-20",
    }
    with_doi = crossref_reference(record, with_doi=True)
    without = crossref_reference(record, with_doi=False)
    assert with_doi is not None and without is not None
    assert (with_doi.title, with_doi.doi, with_doi.first_page) == ("A study", "10.1/x", "10")
    assert without.doi is None and "10.1/x" not in (without.raw_text or "")
    assert crossref_reference({"title": ["No venue"]}, with_doi=True) is None


def test_score_case_per_reference_and_paper_level() -> None:
    profile = ManuscriptProfile(
        authors=[
            ResolvedAuthor(
                idx=0,
                name="A",
                openalex_id="A9",
                method=AuthorMethod.MANUSCRIPT_RECORD,
                confidence=1,
            )
        ]
    )
    enrichment = Enrichment(manuscript=profile)
    retracted = score_case(
        _case(Injection.RETRACTED, [0, 2]),
        5,
        CheckResult(
            flags=[
                _flag("C1", "retracted_reference", 0),
                _flag("C2", "unresolved_reference", 4),
                _flag("C2", "ambiguous_reference", 3, Severity.INFO),
            ]
        ),
        enrichment,
    )
    assert (retracted.injected, retracted.detected, retracted.other_flags) == (2, 1, {"C2": 1})

    stacked = score_case(
        _case(Injection.JOURNAL_STACKING, [], "S1"),
        5,
        CheckResult(
            flags=[_flag("C4", "journal_concentration", None, details={"off_topic": True})]
        ),
        enrichment,
    )
    assert (stacked.injected, stacked.detected, stacked.off_topic) == (1, 1, True)

    author = score_case(
        _case(Injection.AUTHOR_RETRACTIONS, [], "A9"),
        3,
        CheckResult(flags=[_flag("C5", "author_retractions", None, author_idx=0)]),
        enrichment,
    )
    assert author.detected == 1
    other_author = score_case(
        _case(Injection.AUTHOR_RETRACTIONS, [], "A8"),
        3,
        CheckResult(flags=[_flag("C5", "author_retractions", None, author_idx=0)]),
        enrichment,
    )
    assert other_author.detected == 0


def test_aggregate_recall_and_control_rates() -> None:
    def result(
        kind: Injection, injected: int, detected: int, flags: list[str] | None = None
    ) -> CaseResult:
        return CaseResult(
            case_id=kind.value,
            injection=kind,
            n_refs=10,
            injected=injected,
            detected=detected,
            paper_flags=flags or [],
            seconds=1.0,
        )

    metrics = aggregate(
        [
            result(Injection.RETRACTED, 3, 3),
            result(Injection.RETRACTED, 3, 2),
            result(Injection.SELF_CITATION, 1, 0),
            result(Injection.CONTROL, 0, 0, ["C3:self_citation"]),
            result(Injection.CONTROL, 0, 0),
        ]
    )
    assert metrics["c1_retracted_recall"] == round(5 / 6, 4)
    assert metrics["c3_self_citation_recall"] == 0.0
    assert metrics["c3_false_positive_rate"] == 0.5
    assert metrics["c2_fabricated_recall"] is None


def test_committed_cases_are_consistent() -> None:
    _, gold = load_set("refs-oa-200")
    cases = load_cases()
    assert {c.injection for c in cases} == set(Injection)
    for case in cases:
        refs = case.references(gold)
        assert len(refs) == case.base_count + len(case.injected)
        if case.injection in (Injection.RETRACTED, Injection.FABRICATED, Injection.WRONG_DOI):
            assert case.injected_idx
        if case.injection in (Injection.JOURNAL_STACKING, Injection.AUTHOR_RETRACTIONS):
            assert case.target_id
