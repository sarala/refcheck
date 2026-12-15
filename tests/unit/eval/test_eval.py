from pathlib import Path

from refcheck.eval.align import align
from refcheck.eval.compare import compare
from refcheck.eval.datasets import (
    GoldPaper,
    Paper,
    Split,
    assign_split,
    read_gold,
    read_manifest,
    write_gold,
    write_manifest,
)
from refcheck.eval.metrics import Outcome, PaperResult, aggregate, score_paper
from refcheck.eval.run import strip_identifiers
from refcheck.parsing.models import PersonName, RawReference
from refcheck.resolvers.models import (
    Candidate,
    Features,
    MatchStatus,
    Method,
    ResolutionStats,
    ResolvedReference,
    ScoredCandidate,
    Source,
)


def _ref(idx: int, text: str, doi: str | None = None) -> RawReference:
    return RawReference(idx=idx, raw_text=text, title=text, doi=doi)


GOLD = [
    _ref(0, "Fraud: retracted articles are still being cited. Nature 2000", "10.1038/35042753"),
    _ref(1, "Misconduct accounts for the majority of retracted publications", "10.1073/pnas.1"),
    _ref(2, "Retraction guidelines COPE council web page"),
    _ref(3, "Why and how do journals retract articles Medline", "10.1136/jme.2010.040964"),
]


def test_alignment_survives_dropped_and_extra_references() -> None:
    predicted = [
        _ref(0, "Fraud retracted articles are still being cited Nature 2000"),
        _ref(1, "Page header noise that GROBID mistook for a reference"),
        _ref(2, "Why and how do journals retract articles? Medline"),
    ]
    assert align(predicted, GOLD) == {0: 0, 2: 3}


def _resolved(
    idx: int, doi: str | None, status: MatchStatus, conf: float, top: str | None = None
) -> ResolvedReference:
    cands = []
    if top or doi:
        cand = Candidate(sources=[Source.CROSSREF], doi=top or doi, title="t")
        cands = [
            ScoredCandidate(candidate=cand, features=Features(), score=conf, via=Method.SEARCH)
        ]
    return ResolvedReference(
        idx=idx, status=status, method=Method.SEARCH, doi=doi, confidence=conf, candidates=cands
    )


def test_outcomes_and_aggregate_metrics() -> None:
    predicted = [_ref(i, g.raw_text or "") for i, g in enumerate(GOLD[:3])]
    resolved = [
        _resolved(0, "10.1038/35042753", MatchStatus.MATCHED, 0.95),
        _resolved(1, None, MatchStatus.AMBIGUOUS, 0.8, top="10.1073/pnas.1").model_copy(
            update={"decision_path": ["search: crossref failed"]}
        ),
        _resolved(2, "10.9999/x", MatchStatus.MATCHED, 0.9),
    ]
    refs, _ = score_paper(predicted, GOLD, resolved, {0: 0, 1: 1, 2: 2})
    assert [r.outcome for r in refs] == [
        Outcome.CORRECT,
        Outcome.ABSTAINED,
        Outcome.NO_GOLD,
        Outcome.MISSED,
    ]
    assert refs[1].top_candidate_correct
    assert [r.api_error for r in refs] == [False, True, False, False]

    paper = PaperResult(
        pmcid="PMC1",
        n_gold=4,
        n_pred=3,
        resolve_seconds=1.5,
        stats=ResolutionStats(
            openalex_searches=3, api_calls={"crossref.search": 3}, cache_hits={"crossref.search": 1}
        ),
        refs=refs,
    )
    m = aggregate([paper], search_cost_usd=0.001)
    assert (m["correct"], m["wrong"], m["abstained"], m["missed_by_parser"]) == (1, 0, 1, 1)
    assert m["precision"] == 1.0
    assert m["recall"] == round(1 / 3, 4)
    assert m["abstained_top_candidate_correct"] == 1.0
    assert m["refs_with_api_errors"] == 1
    assert m["cache_hit_rate"] == 0.25
    assert m["openalex_cost_usd_per_paper"] == 0.003


def test_strip_identifiers_removes_ids_from_fields_and_text() -> None:
    ref = RawReference(
        idx=0,
        raw_text="Smith J. Title. J Foo. 2020. doi: 10.1234/abc PMID: 123",
        doi="10.1234/abc",
        pmid="123",
        authors=[PersonName(surname="Smith")],
    )
    out = strip_identifiers(ref)
    assert (out.doi, out.pmid) == (None, None)
    assert out.raw_text == "Smith J. Title. J Foo. 2020."


def test_dataset_files_round_trip(tmp_path: Path) -> None:
    paper = Paper(
        pmcid="PMC1",
        journal="PLoS One",
        year=2020,
        license="cc by",
        split=assign_split("PMC1"),
        n_refs=1,
        pdf_urls=["https://a", "https://b"],
    )
    write_manifest(tmp_path / "m.csv", [paper])
    write_gold(tmp_path / "g.jsonl.gz", [GoldPaper(pmcid="PMC1", references=GOLD[:1])])
    assert read_manifest(tmp_path / "m.csv") == [paper]
    assert read_gold(tmp_path / "g.jsonl.gz")["PMC1"].references[0].doi == "10.1038/35042753"


def test_split_is_stable_and_roughly_a_quarter() -> None:
    splits = [assign_split(f"PMC{i}") for i in range(2000)]
    assert assign_split("PMC42") == assign_split("PMC42")
    assert 0.2 < splits.count(Split.DEV) / len(splits) < 0.3


def test_compare_table() -> None:
    base = {
        "run_id": "a",
        "set": "s",
        "split": "dev",
        "parser": "jats",
        "metrics": {"f1": 0.9, "wrong": 5, "papers": 10},
    }
    head = {
        "run_id": "b",
        "set": "s",
        "split": "dev",
        "parser": "jats",
        "metrics": {"f1": 0.92, "wrong": 7, "papers": 10},
    }
    table = compare(base, head)
    assert "| f1 | 0.9 | 0.92 | +0.02 | better |" in table
    assert "| wrong | 5 | 7 | +2 | worse |" in table
    assert "| papers | 10 | 10 | 0 |  |" in table


def test_refs_oa_200_is_complete() -> None:
    from refcheck.eval.datasets import load_set

    papers, gold = load_set("refs-oa-200")
    assert len(papers) == 200
    assert len({p.pmcid for p in papers}) == 200
    assert all(len(gold[p.pmcid].references) == p.n_refs for p in papers)
    assert all(p.split == assign_split(p.pmcid) for p in papers)
    assert all(p.pdf_urls for p in papers)


def test_gold_doi_dashes_match_hyphens() -> None:
    from refcheck.eval.metrics import _doi

    assert _doi("10.1556/SOCEC.26.2004.2\u20133.2") == "10.1556/socec.26.2004.2-3.2"
