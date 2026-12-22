"""Evaluate one LLM module on a labelled set: accuracy, tokens, cost and latency.

- `relevance-pairs`: ReferenceRelevanceJudge. Labels come from how the pairs were built.
- `retracted-cites-100`: CitationContextClassifier. Labels are made by hand (labels.csv).

    uv run python -m refcheck.eval.run --set relevance-pairs --split dev --llm gemini-3.5-flash-lite
"""

import asyncio
import csv
import json
import logging
import os
import statistics
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

import httpx
from pydantic import BaseModel

from refcheck.cache import Cache, SqliteCache
from refcheck.eval.datasets import Split
from refcheck.llm.engine import LLMCall
from refcheck.llm.factory import LLMClient, build_llm
from refcheck.llm.models import ContextLabel, JudgmentStatus, RelevanceLabel
from refcheck.llm.review import CRITICAL
from refcheck.llm.settings import load_llm_config
from refcheck.resolvers.factory import USER_AGENT
from refcheck.resolvers.http import ApiError
from refcheck.resolvers.openalex import OpenAlexClient
from refcheck.resolvers.settings import load_resolution_config

log = logging.getLogger(__name__)

RELEVANCE_SET = "relevance-pairs"
CONTEXT_SET = "retracted-cites-100"
LLM_SETS = (RELEVANCE_SET, CONTEXT_SET)
EVAL_MAX_CALLS = 100_000  # the provider's quota is the limit, not the per-job budget


class ContextGold(StrEnum):
    """Hand label: do the authors show that they know the cited work has a problem?"""

    CRITICAL = "critical"  # yes: retracted, discredited, doubted or disagreed with
    RELIES = "relies"  # no: cited, used or built on as if it were sound
    UNCLEAR = "unclear"  # the passage does not show it


class RelevancePair(BaseModel):
    pair_id: str
    split: Split
    manuscript_id: str  # OpenAlex ids; abstracts are fetched, not stored
    manuscript_title: str
    cited_id: str
    cited_title: str
    label: RelevanceLabel  # relevant: in the paper's own list; unrelated: from another field


class ContextCase(BaseModel):
    """One citation of a retracted work, taken from a CC BY paper."""

    case_id: str
    split: Split
    pmcid: str
    citing_doi: str | None = None
    citing_title: str
    citing_date: str
    cited_doi: str
    cited_work: str
    retraction_date: str
    stratum: str = "random"
    section: str | None = None
    # Previous and citing sentence, with the citation marked (refcheck.parsing.contexts).
    passage: str


class Prediction(BaseModel):
    case_id: str
    gold: str
    predicted: str
    status: JudgmentStatus
    rationale: str


def load_pairs(datasets_dir: Path) -> list[RelevancePair]:
    path = datasets_dir / RELEVANCE_SET / "pairs.jsonl"
    return [RelevancePair.model_validate_json(x) for x in path.read_text().splitlines() if x]


def load_contexts(datasets_dir: Path) -> list[ContextCase]:
    path = datasets_dir / CONTEXT_SET / "contexts.jsonl"
    return [ContextCase.model_validate_json(x) for x in path.read_text().splitlines() if x]


def load_labels(datasets_dir: Path) -> dict[str, ContextGold]:
    path = datasets_dir / CONTEXT_SET / "labels.csv"
    if not path.exists():
        raise SystemExit(f"{path} is missing: the contexts have not been labelled yet")
    with path.open(newline="") as f:
        return {r["case_id"]: ContextGold(r["label"]) for r in csv.DictReader(f)}


async def _abstracts(ids: list[str], cache: Cache) -> dict[str, str]:
    cfg = load_resolution_config().openalex
    headers = {"User-Agent": USER_AGENT}
    async with httpx.AsyncClient(
        base_url=cfg.base_url, timeout=cfg.timeout_seconds, headers=headers
    ) as http:
        client = OpenAlexClient(http, cache, cfg, os.environ.get("OPENALEX_API_KEY") or None)

        async def one(openalex_id: str) -> str | None:
            try:
                return await client.abstract(openalex_id)
            except ApiError:
                log.warning("abstract lookup failed: %s", openalex_id)
                return None

        unique = list(dict.fromkeys(ids))
        texts = await asyncio.gather(*(one(i) for i in unique))
    return {i: t for i, t in zip(unique, texts, strict=True) if t}


def class_metrics(pairs: list[tuple[str, str]], classes: list[str]) -> dict[str, float | None]:
    """Accuracy, macro F1 over classes present in gold, and per-class precision and recall."""
    out: dict[str, float | None] = {
        "accuracy": round(sum(g == p for g, p in pairs) / len(pairs), 4) if pairs else None
    }
    f1s = []
    per_class: dict[str, float | None] = {}
    for c in classes:
        tp = sum(g == c and p == c for g, p in pairs)
        gold, predicted = sum(g == c for g, _ in pairs), sum(p == c for _, p in pairs)
        if gold:
            f1s.append(2 * tp / (gold + predicted))
        per_class[f"{c}_precision"] = round(tp / predicted, 4) if predicted else None
        per_class[f"{c}_recall"] = round(tp / gold, 4) if gold else None
    out["macro_f1"] = round(sum(f1s) / len(f1s), 4) if f1s else None
    return out | per_class


def usage_metrics(calls: list[LLMCall], n_cases: int) -> dict[str, float | int | None]:
    answered = [c for c in calls if c.error is None]
    latency = sorted(c.latency_ms / 1000 for c in answered if not c.cache_hit)
    n = max(n_cases, 1)
    return {
        "input_tokens_per_case": round(sum(c.input_tokens for c in answered) / n, 1),
        "output_tokens_per_case": round(sum(c.output_tokens for c in answered) / n, 1),
        "cost_usd_per_1000_cases": round(1000 * sum(c.cost_usd for c in answered) / n, 4),
        "seconds_per_call_p50": round(statistics.median(latency), 2) if latency else None,
        "seconds_per_call_p95": round(latency[int(0.95 * (len(latency) - 1))], 2)
        if latency
        else None,
        "llm_calls": sum(not c.cache_hit for c in calls),
        "llm_cache_hits": sum(c.cache_hit for c in calls),
        "llm_failed_calls": sum(c.error is not None for c in calls),
    }


def decision(label: ContextLabel) -> ContextGold:
    """The report's decision for a model label: only a critical citation can lower a severity."""
    return ContextGold.CRITICAL if label in CRITICAL else ContextGold.RELIES


def _context_metrics(scored: list[tuple[str, str]]) -> dict[str, float | None]:
    # Gold is the decision, not the model's six labels. Passages the annotator could not
    # decide are left out.
    decided = [
        (g, decision(ContextLabel(p)).value) for g, p in scored if g != ContextGold.UNCLEAR.value
    ]
    metrics = class_metrics(decided, [ContextGold.CRITICAL.value, ContextGold.RELIES.value])
    return {"cases_gold_unclear": len(scored) - len(decided), **metrics}


def _relevance_metrics(scored: list[tuple[str, str]]) -> dict[str, float | None]:
    # Gold is binary by construction, so `tangential` counts as related.
    binary = [(g, "relevant" if p == RelevanceLabel.TANGENTIAL.value else p) for g, p in scored]
    metrics = class_metrics(binary, ["relevant", "unrelated"])
    own = [p for g, p in scored if g == RelevanceLabel.RELEVANT.value]
    share = Counter(own)[RelevanceLabel.TANGENTIAL.value] / len(own) if own else None
    return {**metrics, "own_references_tangential_share": round(share, 4) if own else None}  # type: ignore[arg-type]


def _predict_pairs(pairs: list[RelevancePair], llm: LLMClient, cache: Cache) -> list[Prediction]:
    texts = asyncio.run(
        _abstracts([i for p in pairs for i in (p.manuscript_id, p.cited_id)], cache)
    )
    out = []
    for n, p in enumerate(pairs, 1):
        j = llm.reference_relevance(
            p.manuscript_title, texts.get(p.manuscript_id), p.cited_title, texts.get(p.cited_id)
        )
        out.append(
            Prediction(
                case_id=p.pair_id,
                gold=p.label.value,
                predicted=j.label.value,
                status=j.status,
                rationale=j.rationale,
            )
        )
        log.info("%s/%s %s", n, len(pairs), p.pair_id)
    return out


def _predict_contexts(
    cases: list[ContextCase], labels: dict[str, ContextGold], llm: LLMClient
) -> list[Prediction]:
    out = []
    for n, c in enumerate(cases, 1):
        j = llm.citation_context(c.passage, c.cited_work, c.section)
        out.append(
            Prediction(
                case_id=c.case_id,
                gold=labels[c.case_id].value,
                predicted=j.label.value,
                status=j.status,
                rationale=j.rationale,
            )
        )
        log.info("%s/%s %s", n, len(cases), c.case_id)
    return out


def run(
    set_name: str,
    split: Split,
    limit: int | None,
    cache_path: str,
    out_dir: Path,
    datasets_dir: Path,
    git_sha: str,
    model: str | None,
) -> Path:
    config = load_llm_config()
    cache = SqliteCache(cache_path, frozen=True)
    llm = build_llm(config, cache, model, max_calls=EVAL_MAX_CALLS)
    if llm is None:
        raise SystemExit("LLM sets need the provider key in the environment")
    started = datetime.now(UTC)
    score: Callable[[list[tuple[str, str]]], dict[str, float | None]]
    if set_name == RELEVANCE_SET:
        pairs = [p for p in load_pairs(datasets_dir) if p.split == split][:limit]
        predictions = _predict_pairs(pairs, llm, cache)
        module, score = config.modules.reference_relevance, _relevance_metrics
    else:
        labels = load_labels(datasets_dir)
        cases = [c for c in load_contexts(datasets_dir) if c.split == split and c.case_id in labels]
        predictions = _predict_contexts(cases[:limit], labels, llm)
        module, score = config.modules.citation_context, _context_metrics

    # Cases the provider never answered are reported, not scored as wrong.
    judged = [p for p in predictions if p.status != JudgmentStatus.UNAVAILABLE]
    metrics: dict[str, float | int | None] = {
        "cases": len(predictions),
        "cases_unavailable_failed": len(predictions) - len(judged),
        "invalid_output_failed": sum(p.status == JudgmentStatus.INVALID_OUTPUT for p in judged),
        **score([(p.gold, p.predicted) for p in judged]),
        **usage_metrics(llm.drain_calls(), len(judged)),
    }
    run_id = f"{started:%Y%m%dT%H%M%SZ}-{git_sha}-{set_name}-{split.value}-{llm.model_name}"
    meta: dict[str, object] = {
        "run_id": run_id,
        "set": set_name,
        "split": split.value,
        "parser": "n/a",
        "llm": llm.model_name,
        "llm_config_version": config.version,
        "module_version": module.version,
        "program": module.program or "hand-written",
        "git_sha": git_sha,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
    }
    out = out_dir / run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(
        json.dumps(
            {**meta, "metrics": metrics, "cases": [p.model_dump(mode="json") for p in predictions]},
            indent=1,
        )
        + "\n"
    )
    confusion = Counter((p.gold, p.predicted) for p in judged)
    lines = [
        f"# Eval run {run_id}",
        "",
        f"Set `{set_name}`, split `{split.value}`, model `{llm.model_name}`, "
        f"prompt `{module.program or 'hand-written'}` v{module.version}, commit `{git_sha}`.",
        "",
        "| Metric | Value |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in metrics.items()],
        "",
        "## Gold and predicted labels",
        "",
        "| Gold | Predicted | N |",
        "|---|---|---|",
        *[f"| {g} | {p} | {n} |" for (g, p), n in sorted(confusion.items())],
        "",
    ]
    (out / "summary.md").write_text("\n".join(lines))
    return out
