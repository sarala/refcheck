"""Build the relevance-pairs set from refs-oa-200.

Each paper gives one `relevant` pair (a reference from its own list) and one `unrelated` pair
(a reference from the list of a paper in a different OpenAlex domain). Titles are OpenAlex
metadata (CC0); abstracts are fetched at run time and not stored.

    uv run python -m refcheck.eval.build_relevance
"""

import argparse
import asyncio
import logging
import os
import random
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

from refcheck.cache import SqliteCache
from refcheck.eval.datasets import DATASETS_DIR, Split, load_set
from refcheck.eval.llm_eval import RELEVANCE_SET, RelevancePair
from refcheck.llm.models import RelevanceLabel
from refcheck.resolvers.factory import USER_AGENT
from refcheck.resolvers.http import ApiError
from refcheck.resolvers.normalize import strip_openalex_id
from refcheck.resolvers.openalex import OpenAlexClient
from refcheck.resolvers.settings import load_resolution_config

log = logging.getLogger(__name__)
TRIES_PER_PAPER = 3


def _field_id(work: dict[str, Any]) -> int | None:
    field = ((work.get("primary_topic") or {}).get("field") or {}).get("id")
    return int(str(field).rsplit("/", 1)[-1]) if field else None


def _domain(field_id: int) -> str:
    """OpenAlex domain of an ASJC field code."""
    if field_id in (11, 13, 24, 28, 30):
        return "life"
    if field_id in (12, 14, 18, 20, 32, 33):
        return "social"
    if field_id in (27, 29, 34, 35, 36):
        return "health"
    return "physical"


def _far_apart(a: int, b: int) -> bool:
    # Life and health sciences overlap too much for a safe `unrelated` label.
    da, db = _domain(a), _domain(b)
    return da != db and {da, db} != {"life", "health"}


async def build(seed: int, test_papers: int, cache_path: str, out: Path) -> None:
    rng = random.Random(seed)  # noqa: S311 (sampling, not security)
    papers, gold = load_set("refs-oa-200")
    dev = [p for p in papers if p.split == Split.DEV and p.doi]
    test = [p for p in papers if p.split == Split.TEST and p.doi]
    chosen = dev + rng.sample(test, min(test_papers, len(test)))

    cfg = load_resolution_config().openalex
    cache = SqliteCache(cache_path, frozen=True)
    async with httpx.AsyncClient(
        base_url=cfg.base_url, timeout=cfg.timeout_seconds, headers={"User-Agent": USER_AGENT}
    ) as http:
        client = OpenAlexClient(http, cache, cfg, os.environ.get("OPENALEX_API_KEY") or None)

        async def work(doi: str) -> dict[str, Any] | None:
            try:
                found = await client.work("doi", doi)
            except ApiError:
                return None
            return found if found and found.get("title") and _field_id(found) else None

        rows = []
        for paper in chosen:
            dois = [r.doi for r in gold[paper.pmcid].references if r.doi]
            rows.append((paper, rng.sample(dois, min(TRIES_PER_PAPER, len(dois)))))
        manuscripts = await asyncio.gather(*(work(p.doi or "") for p, _ in rows))
        cited = await asyncio.gather(*(asyncio.gather(*(work(d) for d in ds)) for _, ds in rows))

    usable = [
        (paper, ms, ref)
        for (paper, _), ms, refs in zip(rows, manuscripts, cited, strict=True)
        if ms and (ref := next((r for r in refs if r), None))
    ]
    pairs = []
    times_used: Counter[str] = Counter()
    for paper, ms, ref in usable:
        ms_field = _field_id(ms) or 0
        others = [
            r
            for p, m, r in usable
            if p.split == paper.split
            and _far_apart(ms_field, _field_id(r) or 0)
            and _far_apart(ms_field, _field_id(m) or 0)
        ]
        options = [(ref, RelevanceLabel.RELEVANT)]
        if others:
            # Spread the unrelated references: least used first, ties at random.
            pick = min(others, key=lambda r: (times_used[r["id"]], rng.random()))
            times_used[pick["id"]] += 1
            options.append((pick, RelevanceLabel.UNRELATED))
        for item, label in options:
            pairs.append(
                RelevancePair(
                    pair_id=f"{paper.pmcid}-{label.value}",
                    split=paper.split,
                    manuscript_id=strip_openalex_id(ms["id"]) or "",
                    manuscript_title=ms["title"],
                    cited_id=strip_openalex_id(item["id"]) or "",
                    cited_title=item["title"],
                    label=label,
                )
            )
    out.mkdir(parents=True, exist_ok=True)
    (out / "pairs.jsonl").write_text("".join(p.model_dump_json() + "\n" for p in pairs))
    log.info("%s papers, %s pairs", len(usable), len(pairs))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20261222)
    parser.add_argument("--test-papers", type=int, default=60)
    parser.add_argument("--cache", default="eval/cache/api.sqlite")
    parser.add_argument("--out", type=Path, default=DATASETS_DIR / RELEVANCE_SET)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("refcheck.resolvers").setLevel(logging.WARNING)
    asyncio.run(build(args.seed, args.test_papers, args.cache, args.out))


if __name__ == "__main__":
    main()
