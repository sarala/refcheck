"""Build the refs-oa-200 benchmark set.

Candidates come from a Europe PMC search (CC BY, open access, with PDF), spread over years
and journals. JATS and PDF come from the PMC Open Access subset on AWS Open Data, and the
JATS reference list is stored as gold. Deterministic for a given seed and source state;
the committed manifest is the source of truth afterwards.

    uv run python -m refcheck.eval.build_refs_oa --size 200
"""

import argparse
import calendar
import itertools
import json
import logging
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

from refcheck.eval.datasets import (
    DATASETS_DIR,
    GoldPaper,
    Paper,
    assign_split,
    write_gold,
    write_manifest,
)
from refcheck.parsing.jats import parse_jats

log = logging.getLogger(__name__)

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
# PMC Open Access subset on AWS Open Data: publisher JATS and PDF per article version.
PMC_S3 = "https://pmc-oa-opendata.s3.amazonaws.com"
QUERY = 'OPEN_ACCESS:y AND LICENSE:"cc by" AND HAS_PDF:y AND IN_EPMC:y AND SRC:MED AND PUB_YEAR:{y}'
YEARS = range(2016, 2025)
PER_MONTH_POOL = 150
MAX_PER_JOURNAL = 2
# Per publisher (DOI prefix), so one large open access publisher cannot dominate.
MAX_PER_PUBLISHER = 15
MIN_REFS, MAX_REFS = 15, 120
MIN_DOI_SHARE = 0.5
WORKERS = 8
POOL_CACHE = Path("eval/cache/build")


def _get(client: httpx.Client, url: str, **params: str) -> httpx.Response:
    """GET with retries; Europe PMC answers 503 or times out under load."""
    for attempt in range(6):
        try:
            response = client.get(url, params=params)
        except httpx.TransportError:
            time.sleep(2**attempt)
            continue
        if response.status_code in (429, 500, 502, 503, 504):
            time.sleep(2**attempt)
            continue
        return response
    raise RuntimeError(f"Europe PMC unavailable: {url}")


def _month_pool(client: httpx.Client, year: int, month: int) -> list[dict[str, Any]]:
    """One month of candidates, cached; an empty list if Europe PMC is unavailable."""
    cached = POOL_CACHE / "months" / f"{year}-{month:02d}.json"
    if cached.exists():
        stored: list[dict[str, Any]] = json.loads(cached.read_text())
        return stored
    last = calendar.monthrange(year, month)[1]
    window = f"FIRST_PDATE:[{year}-{month:02d}-01 TO {year}-{month:02d}-{last}]"
    try:
        response = _get(
            client,
            f"{EPMC}/search",
            query=f"{QUERY.format(y=year)} AND {window}",
            format="json",
            resultType="lite",
            pageSize=str(PER_MONTH_POOL),
            cursorMark="*",
        )
    except RuntimeError:
        log.warning("Europe PMC unavailable for %s-%02d; rerun to fill it", year, month)
        return []
    if response.status_code != 200:
        return []
    results: list[dict[str, Any]] = response.json()["resultList"]["result"]
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text(json.dumps(results))
    return results


def _pool(client: httpx.Client, year: int) -> list[dict[str, Any]]:
    """Candidates for one year, a page per month so no single publisher's bulk upload
    dominates the year."""
    with ThreadPoolExecutor(max_workers=3) as executor:
        pages = executor.map(lambda m: _month_pool(client, year, m), range(1, 13))
        return [r for page in pages for r in page]


def _publisher(record: dict[str, Any]) -> str:
    return (record.get("doi") or "none/").split("/")[0]


def _s3_article(client: httpx.Client, pmcid: str) -> tuple[bytes, str, str] | None:
    """Latest version of an article in the PMC Open Access bucket: (JATS, PDF URL, licence).

    Cached on disk (an empty file marks an article to skip) so a rebuild is quick.
    """
    cached = POOL_CACHE / "jats" / f"{pmcid}.xml"
    meta_path = cached.with_suffix(".json")
    if cached.exists():
        if not cached.stat().st_size:
            return None
        meta = json.loads(meta_path.read_text())
        return cached.read_bytes(), meta["pdf_url"], meta["license"]

    def skip() -> None:
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(b"")

    try:
        listing = _get(client, f"{PMC_S3}/", **{"list-type": "2", "prefix": f"{pmcid}."})
        versions = sorted({int(v) for v in re.findall(rf"<Key>{pmcid}\.(\d+)/", listing.text)})
        if not versions:
            skip()
            return None
        base = f"{PMC_S3}/{pmcid}.{versions[-1]}/{pmcid}.{versions[-1]}"
        meta = _get(client, f"{base}.json").json()
        if not meta.get("pdf_url") or (meta.get("license_code") or "").upper() != "CC BY":
            skip()
            return None
        xml = _get(client, f"{base}.xml")
    except (RuntimeError, ValueError):
        return None  # transient: retried on the next build
    if xml.status_code != 200:
        skip()
        return None
    cached.parent.mkdir(parents=True, exist_ok=True)
    pdf_url = f"{base}.pdf"
    meta_path.write_text(json.dumps({"pdf_url": pdf_url, "license": "CC BY"}))
    cached.write_bytes(xml.content)
    return xml.content, pdf_url, "CC BY"


def build(size: int, seed: int, out: Path) -> None:
    rng = random.Random(seed)  # noqa: S311 (sampling, not security)
    candidates: list[dict[str, Any]] = []
    with httpx.Client(timeout=60, headers={"User-Agent": "refcheck-eval"}) as client:
        for year in YEARS:
            pool = [r for r in _pool(client, year) if r.get("pmcid")]
            rng.shuffle(pool)
            candidates += pool
            log.info("year %s: %s candidates", year, len(pool))
        rng.shuffle(candidates)

        per_journal: dict[str, int] = {}
        per_publisher: dict[str, int] = {}
        # First pass balances years; a second pass fills any shortfall from the rest.
        year_caps = [-(-size // len(YEARS)), size]
        per_year_target = year_caps[0]
        per_year: dict[int, int] = {}
        accepted: set[str] = set()
        papers: list[Paper] = []
        gold: list[GoldPaper] = []

        def eligible(record: dict[str, Any]) -> bool:
            journal = record.get("journalTitle") or "unknown"
            year = int(record["pubYear"])
            return (
                record["pmcid"] not in accepted
                and per_publisher.get(_publisher(record), 0) < MAX_PER_PUBLISHER
                and per_journal.get(journal, 0) < MAX_PER_JOURNAL
                and per_year.get(year, 0) < per_year_target
            )

        def fetch(
            record: dict[str, Any],
        ) -> tuple[dict[str, Any], GoldPaper | None, list[str]]:
            article = _s3_article(client, record["pmcid"])
            if article is None:
                return record, None, []
            xml, pdf_url, _ = article
            try:
                refs = parse_jats(xml).references
            except Exception as exc:  # skip any malformed document
                log.info("skipped %s: %s", record["pmcid"], type(exc).__name__)
                return record, None, []
            with_doi = sum(1 for r in refs if r.doi)
            if not MIN_REFS <= len(refs) <= MAX_REFS or with_doi < MIN_DOI_SHARE * len(refs):
                return record, None, []
            europe_pmc = f"https://europepmc.org/articles/{record['pmcid']}?pdf=render"
            return record, GoldPaper(pmcid=record["pmcid"], references=refs), [pdf_url, europe_pmc]

        # Fetch in parallel batches but accept in the shuffled order, which keeps the
        # selection deterministic.
        with ThreadPoolExecutor(max_workers=WORKERS) as executor:
            for per_year_target in year_caps:  # noqa: B007 (read by eligible())
                queue = iter(candidates)
                while len(papers) < size:
                    chunk = list(itertools.islice(queue, WORKERS * 4))
                    if not chunk:
                        break
                    batch = [r for r in chunk if eligible(r)]
                    for record, gold_paper, pdf_urls in executor.map(fetch, batch):
                        if gold_paper is None or len(papers) >= size or not eligible(record):
                            continue
                        journal = record.get("journalTitle") or "unknown"
                        year = int(record["pubYear"])
                        pmcid = record["pmcid"]
                        papers.append(
                            Paper(
                                pmcid=pmcid,
                                doi=(record.get("doi") or "").lower() or None,
                                journal=journal,
                                year=year,
                                license="cc by",
                                split=assign_split(pmcid),
                                n_refs=len(gold_paper.references),
                                pdf_urls=pdf_urls,
                            )
                        )
                        gold.append(gold_paper)
                        accepted.add(pmcid)
                        publisher = _publisher(record)
                        per_publisher[publisher] = per_publisher.get(publisher, 0) + 1
                        per_journal[journal] = per_journal.get(journal, 0) + 1
                        per_year[year] = per_year.get(year, 0) + 1
                        log.info("accepted %s, %s/%s", pmcid, len(papers), size)

    out.mkdir(parents=True, exist_ok=True)
    papers.sort(key=lambda p: p.pmcid)
    gold.sort(key=lambda g: g.pmcid)
    write_manifest(out / "manifest.csv", papers)
    write_gold(out / "gold.jsonl.gz", gold)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, default=200)
    parser.add_argument("--seed", type=int, default=20261215)
    parser.add_argument("--out", type=Path, default=DATASETS_DIR / "refs-oa-200")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    build(args.size, args.seed, args.out)


if __name__ == "__main__":
    main()
