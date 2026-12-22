"""Run checks C1 to C5 on the synthetic-injection set and report recall per check.

Each case goes through resolution, enrichment and the checks exactly as in the pipeline.
Recall is measured on injected problems; control cases (nothing injected) show how often
each check fires on a clean list.
"""

import argparse
import asyncio
import json
import logging
import statistics
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import BaseModel, Field

from refcheck.cache import Cache, SqliteCache
from refcheck.checks.models import CheckInput, CheckResult, Flag, Severity
from refcheck.checks.run import run_checks
from refcheck.checks.settings import ChecksConfig, load_checks_config
from refcheck.enrichment.factory import HttpEnricherFactory
from refcheck.enrichment.models import Enrichment
from refcheck.eval.datasets import GoldPaper, Split, load_set
from refcheck.eval.synthetic import SET_NAME, Injection, SyntheticCase, load_cases
from refcheck.parsing.models import ParsedManuscript
from refcheck.resolvers.factory import HttpResolverFactory
from refcheck.resolvers.retraction_watch import CSV_URL, MemoryRetractionIndex
from refcheck.resolvers.settings import ResolutionConfig, load_resolution_config

log = logging.getLogger(__name__)


class CaseResult(BaseModel):
    case_id: str
    injection: Injection
    n_refs: int
    injected: int
    detected: int  # injected references flagged (per-reference injections) or 0/1 per case
    # Flags at review or high on references that were not injected, by check.
    other_flags: dict[str, int] = Field(default_factory=dict)
    # Paper-level flags raised, by check and code.
    paper_flags: list[str] = Field(default_factory=list)
    off_topic: bool | None = None
    metrics: dict[str, float | int | None] = Field(default_factory=dict)
    seconds: float
    api_calls: dict[str, int] = Field(default_factory=dict)
    cache_hits: dict[str, int] = Field(default_factory=dict)
    api_errors: int = 0
    openalex_cost_usd: float = 0.0
    error: str | None = None


def _at_least_review(flag: Flag) -> bool:
    return flag.severity in (Severity.REVIEW, Severity.HIGH)


def score_case(
    case: SyntheticCase, n_refs: int, result: CheckResult, enrichment: Enrichment
) -> CaseResult:
    injected = set(case.injected_idx)
    detected_refs: set[int] = set()
    other: Counter[str] = Counter()
    paper_flags = []
    off_topic = None
    authors = {a.idx: a.openalex_id for a in enrichment.manuscript.authors}
    detected = 0
    for f in result.flags:
        if f.reference_idx is None:
            paper_flags.append(f"{f.check_id}:{f.code}")
        elif f.reference_idx not in injected:
            if _at_least_review(f):
                other[f.check_id] += 1
            continue
        kind = case.injection
        per_ref_hit = (kind == Injection.RETRACTED and f.code == "retracted_reference") or (
            kind in (Injection.FABRICATED, Injection.WRONG_DOI)
            and f.check_id == "C2"
            and _at_least_review(f)
        )
        if per_ref_hit and f.reference_idx is not None:
            detected_refs.add(f.reference_idx)
        elif kind == Injection.SELF_CITATION and f.check_id == "C3":
            detected = 1
        elif kind == Injection.JOURNAL_STACKING and f.code == "journal_concentration":
            detected = 1
            off_topic = bool(f.details.get("off_topic"))
        elif (
            kind == Injection.AUTHOR_RETRACTIONS
            and f.code == "author_retractions"
            and authors.get(f.author_idx if f.author_idx is not None else -1) == case.target_id
        ):
            detected = 1
    per_ref = case.injection in (Injection.RETRACTED, Injection.FABRICATED, Injection.WRONG_DOI)
    return CaseResult(
        case_id=case.case_id,
        injection=case.injection,
        n_refs=n_refs,
        injected=len(injected) if per_ref else int(case.injection != Injection.CONTROL),
        detected=len(detected_refs) if per_ref else detected,
        other_flags=dict(sorted(other.items())),
        paper_flags=sorted(paper_flags),
        off_topic=off_topic,
        metrics=result.metrics,
        seconds=0.0,
    )


async def _run_case(
    case: SyntheticCase,
    gold: dict[str, GoldPaper],
    resolver: HttpResolverFactory,
    enricher: HttpEnricherFactory,
    index: MemoryRetractionIndex,
    checks: ChecksConfig,
) -> CaseResult:
    refs = case.references(gold)
    start = time.monotonic()
    async with resolver.open() as linker:
        resolved, stats = await linker.resolve_all(refs)
    manuscript = ParsedManuscript(doi=case.manuscript_doi, references=refs)
    async with enricher.open(index) as e:
        enrichment = await e.enrich(manuscript, resolved)
    result = run_checks(
        CheckInput(references=refs, resolved=resolved, enrichment=enrichment), checks
    )
    out = score_case(case, len(refs), result, enrichment)
    out.seconds = round(time.monotonic() - start, 3)
    out.api_calls = _sum(stats.api_calls, enrichment.stats.api_calls)
    out.cache_hits = _sum(stats.cache_hits, enrichment.stats.cache_hits)
    out.api_errors = sum(stats.api_errors.values()) + sum(enrichment.stats.api_errors.values())
    out.openalex_cost_usd = round(stats.openalex_cost_usd + enrichment.stats.openalex_cost_usd, 4)
    return out


def _sum(a: dict[str, int], b: dict[str, int]) -> dict[str, int]:
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, 0) + v
    return out


def _ratio(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


def aggregate(results: list[CaseResult]) -> dict[str, float | int | None]:
    ok = [r for r in results if r.error is None]

    def of(kind: Injection) -> list[CaseResult]:
        return [r for r in ok if r.injection == kind]

    def recall(kind: Injection) -> float | None:
        cases = of(kind)
        return _ratio(sum(r.detected for r in cases), sum(r.injected for r in cases))

    controls = of(Injection.CONTROL)
    stacking = [r for r in of(Injection.JOURNAL_STACKING) if r.detected]
    seconds = sorted(r.seconds for r in ok)
    calls = sum(sum(r.api_calls.values()) for r in ok)
    hits = sum(sum(r.cache_hits.values()) for r in ok)

    def control_rate(prefix: str) -> float | None:
        return _ratio(
            sum(1 for r in controls if any(f.startswith(prefix) for f in r.paper_flags)),
            len(controls),
        )

    return {
        "cases": len(results),
        "cases_failed": len(results) - len(ok),
        "c1_retracted_recall": recall(Injection.RETRACTED),
        "c2_fabricated_recall": recall(Injection.FABRICATED),
        "c2_wrong_doi_recall": recall(Injection.WRONG_DOI),
        "c3_self_citation_recall": recall(Injection.SELF_CITATION),
        "c4_journal_stacking_recall": recall(Injection.JOURNAL_STACKING),
        "c4_stacking_off_topic_share": _ratio(
            sum(1 for r in stacking if r.off_topic), len(stacking)
        ),
        "c5_author_retractions_recall": recall(Injection.AUTHOR_RETRACTIONS),
        "c3_false_positive_rate": control_rate("C3:"),
        "c4_false_positive_rate": control_rate("C4:"),
        "c5_flags_per_control": _ratio(
            sum(r.paper_flags.count("C5:author_retractions") for r in controls), len(controls)
        ),
        "c1_flags_per_control": _ratio(
            sum(r.other_flags.get("C1", 0) for r in controls), len(controls)
        ),
        "c2_flags_per_control": _ratio(
            sum(r.other_flags.get("C2", 0) for r in controls), len(controls)
        ),
        "control_self_citation_share_median": _median(
            [r.metrics.get("self_citation_share") for r in controls]
        ),
        "control_journal_max_share_median": _median(
            [r.metrics.get("journal_max_share") for r in controls]
        ),
        "seconds_per_case_p50": round(statistics.median(seconds), 2) if seconds else None,
        "seconds_per_case_p95": round(seconds[int(0.95 * (len(seconds) - 1))], 2)
        if seconds
        else None,
        "api_calls": calls,
        "cache_hit_rate": _ratio(hits, hits + calls),
        "api_errors": sum(r.api_errors for r in ok),
        "openalex_cost_usd_per_case": _ratio(sum(r.openalex_cost_usd for r in ok), len(ok)),
    }


def _median(values: list[float | int | None]) -> float | None:
    present = [v for v in values if v is not None]
    return round(statistics.median(present), 4) if present else None


def ensure_retractions_csv(path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with httpx.stream("GET", CSV_URL, follow_redirects=True, timeout=300) as r:
            r.raise_for_status()
            with path.open("wb") as f:
                for chunk in r.iter_bytes():
                    f.write(chunk)
    return path


def write_summary(
    path: Path,
    meta: dict[str, object],
    metrics: dict[str, float | int | None],
    results: list[CaseResult],
) -> None:
    rows = []
    for kind in Injection:
        cases = [r for r in results if r.injection == kind and r.error is None]
        if not cases:
            continue
        injected = sum(r.injected for r in cases)
        detected = sum(r.detected for r in cases)
        recall = _ratio(detected, injected) if injected else "n/a"
        rows.append(f"| {kind.value} | {len(cases)} | {injected} | {detected} | {recall} |")
    lines = [
        f"# Eval run {meta['run_id']}",
        "",
        f"Set `{meta['set']}`, split `{meta['split']}`, commit `{meta['git_sha']}`, "
        f"checks config `{meta['checks_version']}`.",
        "",
        "| Metric | Value |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in metrics.items()],
        "",
        "## By injection",
        "",
        "| Injection | Cases | Injected | Detected | Recall |",
        "|---|---|---|---|---|",
        *rows,
        "",
    ]
    path.write_text("\n".join(lines))


def run(
    split: Split,
    limit: int | None,
    cache_path: str,
    out_dir: Path,
    datasets_dir: Path,
    retractions_csv: Path,
    git_sha: str,
    mailto: str | None,
    api_key: str | None,
) -> Path:
    cases = load_cases(split, datasets_dir)
    cases = cases[:limit] if limit else cases
    _, gold = load_set("refs-oa-200", None, datasets_dir)
    resolution: ResolutionConfig = load_resolution_config()
    checks = load_checks_config()
    cache: Cache = SqliteCache(cache_path, frozen=True)
    resolver = HttpResolverFactory(resolution, cache, mailto, api_key)
    enricher = HttpEnricherFactory(resolution, checks, cache, mailto, api_key)
    index = MemoryRetractionIndex.from_csv(ensure_retractions_csv(retractions_csv))

    started = datetime.now(UTC)
    run_id = f"{started:%Y%m%dT%H%M%SZ}-{git_sha}-{SET_NAME}-{split.value}"
    results: list[CaseResult] = []
    for n, case in enumerate(cases, 1):
        try:
            results.append(asyncio.run(_run_case(case, gold, resolver, enricher, index, checks)))
        except Exception as exc:  # one bad case must not stop the run
            log.warning("%s failed: %s", case.case_id, type(exc).__name__)
            results.append(
                CaseResult(
                    case_id=case.case_id,
                    injection=case.injection,
                    n_refs=0,
                    injected=0,
                    detected=0,
                    seconds=0,
                    error=type(exc).__name__,
                )
            )
        log.info("%s/%s %s", n, len(cases), case.case_id)

    metrics = aggregate(results)
    meta: dict[str, object] = {
        "run_id": run_id,
        "set": SET_NAME,
        "split": split.value,
        "parser": "n/a",
        "git_sha": git_sha,
        "checks_version": checks.version,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
    }
    out = out_dir / run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(
        json.dumps(
            {**meta, "metrics": metrics, "cases": [r.model_dump(mode="json") for r in results]},
            indent=1,
        )
        + "\n"
    )
    write_summary(out / "summary.md", meta, metrics, results)
    return out


def main() -> None:  # pragma: no cover - thin CLI, see refcheck.eval.run
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    raise SystemExit("use: python -m refcheck.eval.run --set synthetic-injection")
