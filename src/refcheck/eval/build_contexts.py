"""Build the retracted-cites-100 set: passages of CC BY papers that cite a retracted work.

Retracted works come from an OpenAlex sample, and need a retraction date in Retraction Watch.
Citing papers are published at least `MIN_MONTHS_AFTER` months after the retraction, the case
C1 flags as `high`. Passages come from the publisher JATS on PMC Open Access (AWS Open Data).

Random passages are mostly plain support or background, so two keyword strata are
over-sampled to get enough of the rarer classes. The stratum is stored with each case.

    uv run python -m refcheck.eval.build_contexts --size 110
"""

import argparse
import datetime as dt
import logging
import os
import random
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

from refcheck.checks.models import clean_title
from refcheck.eval.build_refs_oa import _s3_article
from refcheck.eval.checks_eval import ensure_retractions_csv
from refcheck.eval.datasets import DATASETS_DIR, assign_split
from refcheck.eval.llm_eval import CONTEXT_SET, ContextCase
from refcheck.parsing.contexts import contexts_for, passage
from refcheck.parsing.jats import parse_jats
from refcheck.resolvers.factory import USER_AGENT
from refcheck.resolvers.normalize import clean_doi
from refcheck.resolvers.retraction_watch import MemoryRetractionIndex

log = logging.getLogger(__name__)

OPENALEX = "https://api.openalex.org"
MIN_MONTHS_AFTER = 6
MAX_PER_CITED_WORK = 2
MAX_PER_PAPER = 1
DEV_SHARE = 0.4
# Notices are not manuscripts, although PMC lists them as articles with references.
_NOTICE = re.compile(
    r"^\W*(retract(ed|ion)\b.{0,12}:|retraction|expression of concern|correction|corrigendum|"
    r"erratum|editorial (note|expression)|notice of)",
    re.I,
)
WORDS = (12, 160)  # passage length limits: enough to judge, short enough to read
STRATA: list[tuple[str, float, re.Pattern[str]]] = [
    (
        "retraction_words",
        0.25,
        re.compile(r"retract|withdrawn|fraud|misconduct|fabricat|discredit", re.I),
    ),
    (
        "contrast_words",
        0.20,
        re.compile(r"in contrast|contrary|inconsistent|disagree|conflict|unlike|contradict", re.I),
    ),
    ("random", 0.55, re.compile("")),
]


def _openalex(client: httpx.Client, **params: str) -> list[dict[str, Any]]:
    key = os.environ.get("OPENALEX_API_KEY")
    for _ in range(3):
        try:
            response = client.get(
                f"{OPENALEX}/works", params=params | ({"api_key": key} if key else {})
            )
        except httpx.TransportError:
            continue
        if response.status_code == 200:
            results: list[dict[str, Any]] = response.json()["results"]
            return results
    return []


_WORK_SELECT = "id,doi,title,publication_year,authorships"


def _most_cited_retracted(client: httpx.Client) -> list[dict[str, Any]]:
    """Well-known retractions, whose citations discuss the retraction more often."""
    return _openalex(
        client,
        filter="is_retracted:true,type:article",
        sort="cited_by_count:desc",
        per_page="200",
        select=_WORK_SELECT,
    )


def _retracted_works(client: httpx.Client, seed: int, pages: int) -> list[dict[str, Any]]:
    works: dict[str, dict[str, Any]] = {}
    for page in range(1, pages + 1):
        for work in _openalex(
            client,
            filter="is_retracted:true,cited_by_count:>10,type:article",
            sample=str(pages * 100),
            seed=str(seed),
            per_page="100",
            page=str(page),
            select=_WORK_SELECT,
        ):
            works[work["id"]] = work
    return sorted(works.values(), key=lambda w: str(w["id"]))


def _with_dates(
    works: list[dict[str, Any]], index: MemoryRetractionIndex
) -> list[tuple[dict[str, Any], dt.date]]:
    dated = []
    for work in works:
        doi = clean_doi(work.get("doi"))
        records = index.by_dois([doi]).get(doi, []) if doi else []
        dates = [
            r.retraction_date
            for r in records
            if r.nature.lower() == "retraction" and r.retraction_date
        ]
        if dates and work.get("title"):
            dated.append((work, min(dates)))
    return dated


def _citing(client: httpx.Client, work: dict[str, Any], after: dt.date) -> list[dict[str, Any]]:
    return _openalex(
        client,
        filter=f"cites:{work['id'].rsplit('/', 1)[-1]},from_publication_date:{after},"
        "locations.license:cc-by,has_pmcid:true,is_retracted:false",
        per_page="4",
        select="id,ids,doi,title,publication_date",
    )


def _citing_about_retraction(
    client: httpx.Client, dated: list[tuple[dict[str, Any], dt.date]]
) -> list[tuple[dict[str, Any], dict[str, Any], dt.date]]:
    """Papers that mention retractions in the title or abstract and cite any of the works."""
    by_id = {str(w["id"]): (w, d) for w, d in dated}
    ids = [i.rsplit("/", 1)[-1] for i in by_id]
    jobs = []
    for start in range(0, len(ids), 50):
        for citing in _openalex(
            client,
            filter=f"cites:{'|'.join(ids[start : start + 50])},locations.license:cc-by,"
            "has_pmcid:true,is_retracted:false,title_and_abstract.search:retracted OR retraction",
            per_page="100",
            select="id,ids,doi,title,publication_date,referenced_works",
        ):
            published = dt.date.fromisoformat(citing["publication_date"])
            for ref in citing["referenced_works"]:
                if ref in by_id and by_id[ref][1] < published:
                    jobs.append((citing, *by_id[ref]))
    return jobs


def _describe(work: dict[str, Any]) -> str:
    names = [a["author"]["display_name"] for a in work.get("authorships") or [] if a.get("author")]
    parts = [clean_title(work["title"], 300), ", ".join(names[:3]), str(work["publication_year"])]
    return ". ".join(p for p in parts if p)


def _candidates(
    client: httpx.Client, citing: dict[str, Any], work: dict[str, Any], retracted: dt.date
) -> list[ContextCase]:
    pmcid = "PMC" + str(citing["ids"]["pmcid"]).rstrip("/").rsplit("/", 1)[-1].removeprefix("PMC")
    article = _s3_article(client, pmcid)
    if article is None:
        return []
    try:
        manuscript = parse_jats(article[0])
    except Exception as exc:  # skip any malformed document
        log.info("skipped %s: %s", pmcid, type(exc).__name__)
        return []
    if _NOTICE.search(manuscript.title or "") or _NOTICE.search(citing["title"] or ""):
        return []
    doi = clean_doi(work["doi"])
    ref = next((r for r in manuscript.references if clean_doi(r.doi) == doi), None)
    if ref is None or doi is None:
        return []
    out = []
    for n, context in enumerate(contexts_for(manuscript, ref)):
        text = passage(context, ref.xml_id or "")
        if not WORDS[0] <= len(text.split()) <= WORDS[1]:
            continue
        out.append(
            ContextCase(
                case_id=f"{pmcid}-{ref.idx + 1}-{n + 1}",
                split=assign_split(pmcid, DEV_SHARE),
                pmcid=pmcid,
                citing_doi=clean_doi(citing.get("doi")),
                citing_title=clean_title(manuscript.title or citing["title"], 300),
                citing_date=citing["publication_date"],
                cited_doi=doi,
                cited_work=_describe(work),
                retraction_date=retracted.isoformat(),
                section=context.section,
                passage=text,
            )
        )
    return out


def build(size: int, seed: int, pages: int, retractions: Path, out: Path) -> None:
    rng = random.Random(seed)  # noqa: S311 (sampling, not security)
    index = MemoryRetractionIndex.from_csv(ensure_retractions_csv(retractions))
    with (
        httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT}) as client,
        ThreadPoolExecutor(max_workers=8) as pool,
    ):
        dated = _with_dates(_retracted_works(client, seed, pages), index)
        known = _with_dates(_most_cited_retracted(client), index)
        log.info("%s retracted works with a date", len(dated))
        gap = dt.timedelta(days=30 * MIN_MONTHS_AFTER)
        found = list(pool.map(lambda wd: _citing(client, wd[0], wd[1] + gap), dated))
        jobs = [(c, w, d) for (w, d), cs in zip(dated, found, strict=True) for c in cs]
        jobs += _citing_about_retraction(client, dated)
        jobs += _citing_about_retraction(client, known)
        log.info("%s citing papers", len(jobs))
        groups = list(pool.map(lambda j: _candidates(client, *j), jobs))

    cases = list({c.case_id: c for group in groups for c in group}.values())
    log.info("%s passages", len(cases))
    rng.shuffle(cases)
    per_work: Counter[str] = Counter()
    per_paper: Counter[str] = Counter()
    chosen: list[ContextCase] = []
    for name, share, pattern in STRATA:
        # The last stratum fills whatever the others left.
        target = size if name == "random" else len(chosen) + round(size * share)
        for case in cases:
            if len(chosen) >= target:
                break
            if (
                case in chosen
                or not pattern.search(case.passage)
                or per_work[case.cited_doi] >= MAX_PER_CITED_WORK
                or per_paper[case.pmcid] >= MAX_PER_PAPER
            ):
                continue
            per_work[case.cited_doi] += 1
            per_paper[case.pmcid] += 1
            case.stratum = name
            chosen.append(case)
    rng.shuffle(chosen)
    out.mkdir(parents=True, exist_ok=True)
    (out / "contexts.jsonl").write_text("".join(c.model_dump_json() + "\n" for c in chosen))
    log.info("%s cases: %s", len(chosen), Counter((c.stratum, c.split.value) for c in chosen))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, default=110)
    parser.add_argument("--seed", type=int, default=20261222)
    parser.add_argument("--pages", type=int, default=20, help="retracted works to sample, x100")
    parser.add_argument("--retractions", type=Path, default=Path("eval/cache/retraction_watch.csv"))
    parser.add_argument("--out", type=Path, default=DATASETS_DIR / CONTEXT_SET)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    build(args.size, args.seed, args.pages, args.retractions, args.out)


if __name__ == "__main__":
    main()
