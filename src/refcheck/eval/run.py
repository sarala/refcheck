"""Run a benchmark split and write results.json and summary.md.

`refs-oa-200` measures reference resolution; `synthetic-injection` measures checks C1 to C5
(see refcheck.eval.checks_eval).

Two input modes:
- `jats`: the publisher's reference list with DOI, PMID and PMCID removed. Measures
  resolution on its own; needs no GROBID.
- `grobid`: references parsed from the PDF by GROBID (needs GROBID_URL). Measures parsing
  and resolution end to end, scored against the publisher's list.

    uv run python -m refcheck.eval.run --set refs-oa-200 --split dev --parser jats
"""

import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import statistics
import subprocess
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import httpx

from refcheck.cache import Cache, SqliteCache
from refcheck.eval.align import align
from refcheck.eval.checks_eval import run as run_checks_eval
from refcheck.eval.datasets import DATASETS_DIR, GoldPaper, Paper, Split, load_set
from refcheck.eval.llm_eval import EVAL_MAX_CALLS, LLM_SETS
from refcheck.eval.llm_eval import run as run_llm_eval
from refcheck.eval.metrics import PaperResult, aggregate, calibration_table, score_paper
from refcheck.eval.synthetic import SET_NAME as SYNTHETIC_SET
from refcheck.llm.engine import LLMCall
from refcheck.llm.factory import build_llm
from refcheck.llm.match import LLMAdjudicator
from refcheck.llm.settings import load_llm_config
from refcheck.parsing.grobid import GrobidClient
from refcheck.parsing.models import RawReference
from refcheck.parsing.tei import parse_tei
from refcheck.resolvers.factory import HttpResolverFactory
from refcheck.resolvers.models import ResolutionStats, ResolvedReference
from refcheck.resolvers.settings import ResolutionConfig, load_resolution_config

log = logging.getLogger(__name__)

RUNS_DIR = Path("eval/runs")
_DOI_IN_TEXT = re.compile(r"(https?://(dx\.)?doi\.org/|doi:?\s*)?10\.\d{4,9}/\S+", re.IGNORECASE)
_PMID_IN_TEXT = re.compile(r"\b(PMID|PMCID):?\s*\S+", re.IGNORECASE)


def strip_identifiers(ref: RawReference) -> RawReference:
    """Remove identifiers so the jats mode measures search-based resolution."""
    raw = ref.raw_text
    if raw:
        raw = _PMID_IN_TEXT.sub("", _DOI_IN_TEXT.sub("", raw)).strip()
    return ref.model_copy(
        update={"doi": None, "pmid": None, "pmcid": None, "arxiv_id": None, "raw_text": raw}
    )


def _git_sha() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 (git from PATH)
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _fetch_pdf(paper: Paper) -> bytes:
    for url in paper.pdf_urls:
        try:
            response = httpx.get(url, follow_redirects=True, timeout=60)
        except httpx.HTTPError:
            continue
        if response.status_code == 200 and response.content.startswith(b"%PDF-"):
            return response.content
    raise RuntimeError("no PDF URL returned a PDF")


def _grobid_refs(
    paper: Paper, grobid: GrobidClient, tei_dir: Path
) -> tuple[list[RawReference], float]:
    tei_path = tei_dir / f"{paper.pmcid}.tei.xml"
    start = time.monotonic()
    if not tei_path.exists():
        tei_dir.mkdir(parents=True, exist_ok=True)
        tei_path.write_bytes(grobid.process_fulltext(_fetch_pdf(paper)))
    seconds = time.monotonic() - start
    return parse_tei(tei_path.read_bytes()).references, seconds


async def _resolve_paper(
    factory: HttpResolverFactory, refs: list[RawReference]
) -> tuple[list[ResolvedReference], ResolutionStats, float]:
    start = time.monotonic()
    async with factory.open() as linker:
        resolved, stats = await linker.resolve_all(refs)
    return resolved, stats, time.monotonic() - start


def run_paper(
    paper: Paper,
    gold: GoldPaper,
    parser: str,
    factory: HttpResolverFactory,
    grobid: GrobidClient | None,
    tei_dir: Path,
) -> PaperResult:
    parse_seconds = None
    if parser == "jats":
        predicted = [strip_identifiers(r) for r in gold.references]
    else:
        if grobid is None:
            raise RuntimeError("grobid mode needs GROBID_URL")
        predicted, parse_seconds = _grobid_refs(paper, grobid, tei_dir)
    resolved, stats, seconds = asyncio.run(_resolve_paper(factory, predicted))
    alignment = (
        {r.idx: r.idx for r in predicted} if parser == "jats" else align(predicted, gold.references)
    )
    refs, fields = score_paper(predicted, gold.references, resolved, alignment)
    return PaperResult(
        pmcid=paper.pmcid,
        n_gold=len(gold.references),
        n_pred=len(predicted),
        parse_seconds=parse_seconds,
        resolve_seconds=round(seconds, 3),
        stats=stats,
        parse_fields=fields if parser == "grobid" else {},
        refs=refs,
    )


def _llm_metrics(calls: list[LLMCall], n_papers: int) -> dict[str, float | int | None]:
    return {
        "llm_calls": len(calls),
        "llm_failed_calls": sum(c.error is not None for c in calls),
        "llm_cost_usd_per_paper": round(sum(c.cost_usd for c in calls) / max(n_papers, 1), 6),
        "llm_seconds_per_call_p50": round(
            statistics.median([c.latency_ms for c in calls if not c.cache_hit] or [0]) / 1000, 2
        ),
    }


def _config_hash(config: ResolutionConfig) -> str:
    return hashlib.sha256(config.model_dump_json().encode()).hexdigest()[:12]


def write_summary(
    path: Path,
    meta: dict[str, object],
    metrics: Mapping[str, object],
    papers: list[PaperResult],
) -> None:
    lines = [
        f"# Eval run {meta['run_id']}",
        "",
        f"Set `{meta['set']}`, split `{meta['split']}`, parser `{meta['parser']}`, "
        f"commit `{meta['git_sha']}`, config `{meta['config_hash']}`.",
        "",
        "| Metric | Value |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in metrics.items()],
        "",
        "## Calibration (scorable matches)",
        "",
        "| Confidence | N | Mean confidence | Accuracy |",
        "|---|---|---|---|",
        *[f"| {b} | {n} | {c} | {a} |" for b, n, c, a in calibration_table(papers)],
        "",
    ]
    path.write_text("\n".join(lines))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", default="refs-oa-200")
    parser.add_argument("--split", choices=[s.value for s in Split], default="dev")
    parser.add_argument("--parser", choices=["jats", "grobid"], default="jats")
    parser.add_argument("--limit", type=int, default=None, help="first N papers only")
    parser.add_argument("--cache", default="eval/cache/api.sqlite")
    parser.add_argument("--tei-dir", type=Path, default=Path("eval/cache/tei"))
    parser.add_argument("--out", type=Path, default=RUNS_DIR)
    parser.add_argument("--datasets-dir", type=Path, default=DATASETS_DIR)
    parser.add_argument(
        "--retractions",
        type=Path,
        default=Path("eval/cache/retraction_watch.csv"),
        help="Retraction Watch CSV (downloaded if missing; synthetic-injection only)",
    )
    parser.add_argument(
        "--llm",
        default=None,
        help="model from config/llm.toml; for refs-oa-200 it turns on the match judge",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("refcheck.resolvers").setLevel(logging.WARNING)

    if args.set == SYNTHETIC_SET:
        out = run_checks_eval(
            Split(args.split),
            args.limit,
            args.cache,
            args.out,
            args.datasets_dir,
            args.retractions,
            _git_sha(),
            mailto=os.environ.get("CROSSREF_MAILTO") or None,
            api_key=os.environ.get("OPENALEX_API_KEY") or None,
        )
        print(out)
        print((out / "summary.md").read_text())
        return

    if args.set in LLM_SETS:
        out = run_llm_eval(
            args.set,
            Split(args.split),
            args.limit,
            args.cache,
            args.out,
            args.datasets_dir,
            _git_sha(),
            args.llm,
        )
        print(out)
        print((out / "summary.md").read_text())
        return

    papers, gold = load_set(args.set, Split(args.split), args.datasets_dir)
    papers = papers[: args.limit] if args.limit else papers
    config = load_resolution_config()
    cache: Cache = SqliteCache(args.cache, frozen=True)
    llm = None
    if args.llm:
        llm = build_llm(load_llm_config(), cache, args.llm, max_calls=EVAL_MAX_CALLS)
        if llm is None:
            raise SystemExit("--llm needs the provider key in the environment")
    factory = HttpResolverFactory(
        config,
        cache,
        crossref_mailto=os.environ.get("CROSSREF_MAILTO") or None,
        openalex_api_key=os.environ.get("OPENALEX_API_KEY") or None,
        adjudicator=LLMAdjudicator(llm) if llm else None,
    )
    grobid = None
    if args.parser == "grobid":
        grobid = GrobidClient(os.environ["GROBID_URL"], timeout_seconds=180)

    sha = _git_sha()
    started = datetime.now(UTC)
    run_id = f"{started:%Y%m%dT%H%M%SZ}-{sha}-{args.set}-{args.split}-{args.parser}" + (
        f"-{args.llm}" if args.llm else ""
    )
    results: list[PaperResult] = []
    for n, paper in enumerate(papers, 1):
        try:
            results.append(
                run_paper(paper, gold[paper.pmcid], args.parser, factory, grobid, args.tei_dir)
            )
        except Exception as exc:  # one bad paper must not stop the run
            log.warning("%s failed: %s", paper.pmcid, type(exc).__name__)
            results.append(
                PaperResult(
                    pmcid=paper.pmcid,
                    n_gold=len(gold[paper.pmcid].references),
                    n_pred=0,
                    resolve_seconds=0.0,
                    stats=ResolutionStats(),
                    refs=[],
                    error=type(exc).__name__,
                )
            )
        log.info("%s/%s %s", n, len(papers), paper.pmcid)

    metrics = dict(aggregate(results, config.openalex.search_cost_usd))
    if llm:
        metrics |= _llm_metrics(llm.drain_calls(), len(papers))
    meta: dict[str, object] = {
        "run_id": run_id,
        "set": args.set,
        "split": args.split,
        "parser": args.parser,
        "llm": args.llm,
        "git_sha": sha,
        "config_hash": _config_hash(config),
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
    }
    out = args.out / run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(
        json.dumps(
            {**meta, "metrics": metrics, "papers": [p.model_dump(mode="json") for p in results]},
            indent=1,
        )
        + "\n"
    )
    write_summary(out / "summary.md", meta, metrics, results)
    print(out)
    print((out / "summary.md").read_text())


if __name__ == "__main__":
    main()
