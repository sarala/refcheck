"""Per-reference outcomes and aggregate metrics for a resolution eval run."""

import html
import itertools
import statistics
from enum import StrEnum

from pydantic import BaseModel, Field

from refcheck.parsing.models import RawReference
from refcheck.resolvers.models import MatchStatus, ResolutionStats, ResolvedReference
from refcheck.resolvers.normalize import fold, surname_similarity, title_similarity

CALIBRATION_BINS = [0.0, 0.6, 0.7, 0.8, 0.9, 0.95, 1.0]


class Outcome(StrEnum):
    CORRECT = "correct"  # predicted DOI equals gold DOI
    WRONG = "wrong"  # predicted a different DOI
    ABSTAINED = "abstained"  # gold has a DOI, nothing predicted (ambiguous or unresolved)
    MISSED = "missed"  # gold reference the parser lost (no aligned prediction)
    NO_GOLD = "no_gold"  # gold has no DOI, so the prediction cannot be scored


class RefOutcome(BaseModel):
    gold_idx: int | None
    pred_idx: int | None
    gold_doi: str | None
    pred_doi: str | None
    status: MatchStatus | None
    confidence: float | None
    outcome: Outcome
    doi_in_input: bool = False
    top_candidate_correct: bool = False
    # True when a lookup or search for this reference failed after retries.
    api_error: bool = False
    decision_path: list[str] = Field(default_factory=list)


class PaperResult(BaseModel):
    pmcid: str
    n_gold: int
    n_pred: int
    parse_seconds: float | None = None
    resolve_seconds: float
    stats: ResolutionStats
    parse_fields: dict[str, int] = Field(default_factory=dict)
    refs: list[RefOutcome]
    error: str | None = None


# Publisher XML sometimes types a DOI's hyphen as a dash; registered DOIs use "-".
_DASHES = str.maketrans(dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2212", "-"))


def _doi(value: str | None) -> str | None:
    return html.unescape(value).strip().lower().translate(_DASHES) if value else None


def _api_error(path: list[str]) -> bool:
    # Failures that can change the decision; a failed OpenAlex id enrichment cannot.
    return any(s.endswith("failed") and not s.startswith("openalex id:") for s in path)


def score_paper(
    predicted: list[RawReference],
    gold: list[RawReference],
    resolved: list[ResolvedReference],
    alignment: dict[int, int],
) -> tuple[list[RefOutcome], dict[str, int]]:
    by_pred = {r.idx: r for r in resolved}
    pred_refs = {r.idx: r for r in predicted}
    gold_refs = {r.idx: r for r in gold}
    outcomes: list[RefOutcome] = []

    for p_idx, res in by_pred.items():
        g_idx = alignment.get(p_idx)
        gold_doi = _doi(gold_refs[g_idx].doi) if g_idx is not None else None
        pred_doi = _doi(res.doi)
        top = _doi(res.candidates[0].candidate.doi) if res.candidates else None
        if gold_doi is None:
            outcome = Outcome.NO_GOLD
        elif pred_doi is None:
            outcome = Outcome.ABSTAINED
        else:
            outcome = Outcome.CORRECT if pred_doi == gold_doi else Outcome.WRONG
        outcomes.append(
            RefOutcome(
                gold_idx=g_idx,
                pred_idx=p_idx,
                gold_doi=gold_doi,
                pred_doi=pred_doi,
                status=res.status,
                confidence=res.confidence,
                outcome=outcome,
                doi_in_input=bool(pred_refs[p_idx].doi),
                top_candidate_correct=gold_doi is not None and top == gold_doi,
                api_error=_api_error(res.decision_path),
                decision_path=res.decision_path,
            )
        )

    aligned_gold = set(alignment.values())
    for g in gold:
        if g.idx not in aligned_gold and g.doi:
            outcomes.append(
                RefOutcome(
                    gold_idx=g.idx,
                    pred_idx=None,
                    gold_doi=_doi(g.doi),
                    pred_doi=None,
                    status=None,
                    confidence=None,
                    outcome=Outcome.MISSED,
                )
            )
    return outcomes, _parse_fields(pred_refs, gold_refs, alignment)


def _parse_fields(
    pred: dict[int, RawReference], gold: dict[int, RawReference], alignment: dict[int, int]
) -> dict[str, int]:
    """Field-level agreement between parsed and gold references (counts)."""
    counts = {"aligned": len(alignment)}

    def bump(field: str, ok: bool) -> None:
        counts[f"{field}_total"] = counts.get(f"{field}_total", 0) + 1
        counts[f"{field}_ok"] = counts.get(f"{field}_ok", 0) + int(ok)

    for p_idx, g_idx in alignment.items():
        p, g = pred[p_idx], gold[g_idx]
        if g.title:
            bump("title", bool(p.title) and title_similarity(g.title, p.title or "") >= 0.9)
        g_first = next((a.surname for a in g.authors if a.surname), None)
        if g_first:
            p_first = next((a.surname for a in p.authors if a.surname), None)
            bump("first_author", bool(p_first) and surname_similarity(g_first, p_first or "") > 0)
        if g.year:
            bump("year", p.year == g.year)
        if g.doi:
            bump("doi", _doi(p.doi) == _doi(g.doi))
        if g.venue:
            bump("venue", bool(p.venue) and fold(p.venue or "") == fold(g.venue))
    return counts


def _ratio(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return round(values[0], 3)
    return round(statistics.quantiles(values, n=100, method="inclusive")[int(q) - 1], 3)


def aggregate(papers: list[PaperResult], search_cost_usd: float) -> dict[str, float | int | None]:
    refs = [r for p in papers for r in p.refs]
    count = {o: sum(r.outcome == o for r in refs) for o in Outcome}
    gold_with_doi = sum(
        count[o] for o in (Outcome.CORRECT, Outcome.WRONG, Outcome.ABSTAINED, Outcome.MISSED)
    )
    precision = _ratio(count[Outcome.CORRECT], count[Outcome.CORRECT] + count[Outcome.WRONG])
    recall = _ratio(count[Outcome.CORRECT], gold_with_doi)
    f1 = round(2 * precision * recall / (precision + recall), 4) if precision and recall else None

    no_doi = [r for r in refs if not r.doi_in_input and r.outcome != Outcome.NO_GOLD]
    no_doi_correct = sum(r.outcome == Outcome.CORRECT for r in no_doi)
    no_doi_wrong = sum(r.outcome == Outcome.WRONG for r in no_doi)
    abstained = [r for r in refs if r.outcome == Outcome.ABSTAINED]

    metrics: dict[str, float | int | None] = {
        "papers": len(papers),
        "papers_failed": sum(1 for p in papers if p.error),
        "references": len(refs),
        "gold_dois": gold_with_doi,
        "correct": count[Outcome.CORRECT],
        "wrong": count[Outcome.WRONG],
        "abstained": count[Outcome.ABSTAINED],
        "missed_by_parser": count[Outcome.MISSED],
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "precision_no_doi_in_input": _ratio(no_doi_correct, no_doi_correct + no_doi_wrong),
        "recall_no_doi_in_input": _ratio(no_doi_correct, len(no_doi)),
        "abstained_top_candidate_correct": _ratio(
            sum(r.top_candidate_correct for r in abstained), len(abstained)
        ),
        "ece": _ece(refs),
        # Scorable references whose lookup or search failed; their outcome may be degraded.
        "refs_with_api_errors": sum(r.api_error and r.outcome != Outcome.NO_GOLD for r in refs),
    }

    fields: dict[str, int] = {}
    for p in papers:
        for k, v in p.parse_fields.items():
            fields[k] = fields.get(k, 0) + v
    n_gold = sum(p.n_gold for p in papers)
    n_pred = sum(p.n_pred for p in papers)
    if fields:
        metrics["parse_ref_recall"] = _ratio(fields.get("aligned", 0), n_gold)
        metrics["parse_ref_precision"] = _ratio(fields.get("aligned", 0), n_pred)
        for name in ("title", "first_author", "year", "venue", "doi"):
            metrics[f"parse_{name}_accuracy"] = _ratio(
                fields.get(f"{name}_ok", 0), fields.get(f"{name}_total", 0)
            )

    resolve = [p.resolve_seconds for p in papers if not p.error]
    parse = [p.parse_seconds for p in papers if p.parse_seconds is not None and not p.error]
    metrics["resolve_seconds_p50"] = _percentile(resolve, 50)
    metrics["resolve_seconds_p95"] = _percentile(resolve, 95)
    if parse:
        metrics["parse_seconds_p50"] = _percentile(parse, 50)
        metrics["parse_seconds_p95"] = _percentile(parse, 95)

    calls: dict[str, int] = {}
    hits = 0
    for p in papers:
        for k, v in p.stats.api_calls.items():
            calls[k] = calls.get(k, 0) + v
        hits += sum(p.stats.cache_hits.values())
    total_calls = sum(calls.values())
    for k in sorted(calls):
        metrics[f"api_calls.{k}"] = calls[k]
    metrics["cache_hit_rate"] = _ratio(hits, hits + total_calls)
    # Non-zero means a rate limit or outage affected the run: results are not comparable.
    errors: dict[str, int] = {}
    for p in papers:
        for k, v in p.stats.api_errors.items():
            errors[k] = errors.get(k, 0) + v
    metrics["api_errors"] = sum(errors.values())
    for k in sorted(errors):
        metrics[f"api_errors.{k}"] = errors[k]
    searches = sum(p.stats.openalex_searches for p in papers)
    metrics["openalex_searches_per_paper"] = _ratio(searches, len(papers))
    # Paid-price equivalent with a cold cache, so runs compare whatever was cached.
    metrics["openalex_cost_usd_per_paper"] = _ratio(searches * search_cost_usd, len(papers))
    metrics["llm_cost_usd_per_paper"] = 0.0
    return metrics


def _bins(scored: list[RefOutcome]) -> list[tuple[float, float, list[RefOutcome]]]:
    out = []
    for lo, hi in itertools.pairwise(CALIBRATION_BINS):
        top = hi == CALIBRATION_BINS[-1]
        out.append(
            (
                lo,
                hi,
                [
                    r
                    for r in scored
                    if lo <= (r.confidence or 0) < hi or (top and r.confidence == hi)
                ],
            )
        )
    return out


def _scored(refs: list[RefOutcome]) -> list[RefOutcome]:
    return [
        r
        for r in refs
        if r.outcome in (Outcome.CORRECT, Outcome.WRONG) and r.confidence is not None
    ]


def _ece(refs: list[RefOutcome]) -> float | None:
    """Expected calibration error of confidence for predictions that can be scored."""
    scored = _scored(refs)
    if not scored:
        return None
    total = 0.0
    for _, _, in_bin in _bins(scored):
        if in_bin:
            accuracy = sum(r.outcome == Outcome.CORRECT for r in in_bin) / len(in_bin)
            confidence = sum(r.confidence or 0 for r in in_bin) / len(in_bin)
            total += len(in_bin) / len(scored) * abs(accuracy - confidence)
    return round(total, 4)


CalibrationRow = tuple[str, int, float | None, float | None]


def calibration_table(papers: list[PaperResult]) -> list[CalibrationRow]:
    scored = _scored([r for p in papers for r in p.refs])
    rows: list[CalibrationRow] = []
    for lo, hi, in_bin in _bins(scored):
        acc = _ratio(sum(r.outcome == Outcome.CORRECT for r in in_bin), len(in_bin))
        conf = _ratio(sum(r.confidence or 0 for r in in_bin), len(in_bin))
        rows.append((f"{lo:.2f}-{hi:.2f}", len(in_bin), conf, acc))
    return rows
