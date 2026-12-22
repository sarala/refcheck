from refcheck.eval.datasets import DATASETS_DIR
from refcheck.eval.llm_eval import (
    _context_metrics,
    _relevance_metrics,
    class_metrics,
    load_contexts,
    load_pairs,
    usage_metrics,
)
from refcheck.llm.engine import LLMCall
from refcheck.parsing.contexts import CITE_CLOSE, CITE_OPEN


def test_class_metrics() -> None:
    m = class_metrics([("a", "a"), ("a", "b"), ("b", "b"), ("b", "b")], ["a", "b", "c"])
    assert m["accuracy"] == 0.75
    assert m["a_recall"] == 0.5 and m["a_precision"] == 1.0
    assert m["macro_f1"] == round((2 / 3 + 0.8) / 2, 4)
    assert m["c_recall"] is None


def test_context_metrics_score_the_severity_decision() -> None:
    m = _context_metrics(
        [
            ("critical", "contrasts_or_critiques"),
            ("critical", "discusses_retraction"),
            ("relies", "discusses_retraction"),  # would wrongly lower severity
            ("relies", "unclear"),  # keeps the severity, which is right
            ("unclear", "background"),  # not scored
        ]
    )
    assert m["cases_gold_unclear"] == 1
    assert m["accuracy"] == 0.75
    assert m["critical_recall"] == 1.0
    assert m["critical_precision"] == 0.6667


def test_tangential_counts_as_related() -> None:
    m = _relevance_metrics([("relevant", "tangential"), ("unrelated", "unrelated")])
    assert m["accuracy"] == 1.0
    assert m["own_references_tangential_share"] == 1.0


def test_usage_metrics_exclude_errors_and_cached_latency() -> None:
    base = LLMCall(module="m", module_version="1", model="x")
    calls = [
        base.model_copy(update={"input_tokens": 100, "cost_usd": 0.001, "latency_ms": 500}),
        base.model_copy(update={"input_tokens": 100, "cost_usd": 0.001, "cache_hit": True}),
        base.model_copy(update={"error": "RateLimitError", "latency_ms": 9000}),
    ]
    m = usage_metrics(calls, 2)
    assert m["input_tokens_per_case"] == 100
    assert m["cost_usd_per_1000_cases"] == 1.0
    assert m["seconds_per_call_p95"] == 0.5
    assert (m["llm_calls"], m["llm_cache_hits"], m["llm_failed_calls"]) == (2, 1, 1)


def test_committed_sets_are_well_formed() -> None:
    pairs = load_pairs(DATASETS_DIR)
    assert len({p.pair_id for p in pairs}) == len(pairs)
    cases = load_contexts(DATASETS_DIR)
    assert len({c.case_id for c in cases}) == len(cases)
    assert all(CITE_OPEN in c.passage and CITE_CLOSE in c.passage for c in cases)
    assert all(c.citing_date > c.retraction_date for c in cases)
