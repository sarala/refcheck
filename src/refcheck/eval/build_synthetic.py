"""Build the synthetic-injection benchmark set from refs-oa-200 base papers.

Injected material is real metadata (retracted works from the Retraction Watch dataset,
works by the manuscript's own authors, works from an unrelated journal) or deterministic
recombinations of real references (fabricated references, swapped DOIs). Deterministic
for a given seed and source state; the committed cases file is the source of truth.

    uv run python -m refcheck.eval.build_synthetic --retractions eval/cache/retraction_watch.csv
"""

import argparse
import logging
import math
import os
import random
import re
import string
import time
from pathlib import Path
from typing import Any

import httpx

from refcheck.eval.datasets import DATASETS_DIR, Paper, Split, load_set
from refcheck.eval.synthetic import SET_NAME, Injection, SyntheticCase, write_cases
from refcheck.parsing.models import PersonName, RawReference
from refcheck.resolvers.normalize import clean_doi, strip_openalex_id
from refcheck.resolvers.retraction_watch import CSV_URL, RetractionRecord, parse_csv

log = logging.getLogger(__name__)

OPENALEX = "https://api.openalex.org"
CROSSREF = "https://api.crossref.org"
WORK_SELECT = "id,doi,title,authorships,publication_year,primary_location,biblio,primary_topic"
MAX_BASE_REFS = 40
RETRACTED_PER_CASE = 3  # the last one is given without its DOI
FABRICATED_PER_CASE = 3  # the last one gets a made-up DOI
WRONG_DOI_PER_CASE = 2
# Injected share of the final list for C3 and C4 cases.
TARGET_SHARE = 0.35
# Journals for stacking, with their OpenAlex field, so the stacked journal can be chosen
# outside the manuscript's field.
STACKING_SOURCES = {
    "S2485537415": "Computer Science",  # IEEE Access
    "S10134376": "Business, Management and Accounting",  # Sustainability
    "S6791298": "Physics and Astronomy",  # Physical Review B
    "S133942674": "Chemistry",  # Tetrahedron Letters
    "S58516903": "Environmental Science",  # Journal of Cleaner Production
    "S2738950867": "Medicine",  # Cureus
}


class Http:
    """Sequential, paced GETs with retries. Contact details only from the environment."""

    def __init__(self) -> None:
        self._client = httpx.Client(timeout=60, follow_redirects=True)
        self._oa_key = os.environ.get("OPENALEX_API_KEY") or None
        self._mailto = os.environ.get("CROSSREF_MAILTO") or None
        self.calls: dict[str, int] = {}

    def get(self, base: str, path: str, **params: str) -> dict[str, Any] | None:
        if base == OPENALEX and self._oa_key:
            params["api_key"] = self._oa_key
        if base == CROSSREF and self._mailto:
            params["mailto"] = self._mailto
        kind = "openalex" if base == OPENALEX else "crossref"
        for attempt in range(5):
            time.sleep(0.15 if kind == "openalex" else 0.25)
            self.calls[kind] = self.calls.get(kind, 0) + 1
            try:
                response = self._client.get(base + path, params=params)
            except httpx.TransportError:
                time.sleep(2**attempt)
                continue
            if response.status_code == 404:
                return None
            if response.status_code in (429, 500, 502, 503, 504):
                time.sleep(2**attempt)
                continue
            response.raise_for_status()
            body: dict[str, Any] = response.json()
            return body
        raise RuntimeError(f"{kind} kept failing")


def _raw_text(ref: RawReference, with_doi: bool) -> str:
    names = [f"{a.surname} {''.join(f[0] for f in a.forenames if f)}".strip() for a in ref.authors]
    authors = ", ".join(names[:6]) + (", et al" if len(names) > 6 else "")
    parts = [authors, ref.title, ref.venue]
    text = ". ".join(p for p in parts if p) + "."
    if ref.year:
        text += f" {ref.year}"
        if ref.volume:
            text += f";{ref.volume}"
        if ref.first_page:
            text += f":{ref.first_page}"
        text += "."
    if with_doi and ref.doi:
        text += f" doi:{ref.doi}"
    return text


def _person(given: str | None, family: str | None) -> PersonName:
    return PersonName(forenames=(given or "").split(), surname=family or None)


def crossref_reference(record: dict[str, Any], with_doi: bool) -> RawReference | None:
    title = next(iter(record.get("title") or []), None)
    venue = next(iter(record.get("container-title") or []), None)
    parts = ((record.get("issued") or {}).get("date-parts") or [[None]])[0]
    if not title or not venue or not parts or not parts[0]:
        return None
    title = re.sub(
        r"^\s*(retracted( article)?|retraction( note)?|withdrawn)\s*[:.\-]\s*",
        "",
        title,
        flags=re.I,
    )
    authors = [_person(a.get("given"), a.get("family")) for a in record.get("author") or []]
    ref = RawReference(
        idx=0,
        title=title,
        venue=venue,
        authors=[a for a in authors if a.surname],
        year=parts[0],
        volume=record.get("volume"),
        first_page=(record.get("page") or "").split("-")[0] or None,
        doi=clean_doi(record.get("DOI")) if with_doi else None,
    )
    ref.raw_text = _raw_text(ref, with_doi)
    return ref


def openalex_reference(work: dict[str, Any]) -> RawReference | None:
    source = ((work.get("primary_location") or {}).get("source") or {}).get("display_name")
    if not work.get("title") or not source:
        return None
    authors = []
    for authorship in work.get("authorships") or []:
        name = ((authorship.get("author") or {}).get("display_name") or "").split()
        if name:
            authors.append(PersonName(forenames=name[:-1], surname=name[-1]))
    biblio = work.get("biblio") or {}
    ref = RawReference(
        idx=0,
        title=work["title"],
        venue=source,
        authors=authors,
        year=work.get("publication_year"),
        volume=biblio.get("volume"),
        first_page=biblio.get("first_page"),
        doi=clean_doi(work.get("doi")),
    )
    ref.raw_text = _raw_text(ref, with_doi=True)
    return ref


def _insert(
    rng: random.Random, base: list[RawReference], extra: list[RawReference]
) -> list[RawReference]:
    """Place `extra` at random positions among `base`; returns them with their final idx."""
    slots: list[RawReference | None] = [None] * len(base)
    for ref in extra:
        slots.insert(rng.randint(0, len(slots)), ref)
    return [r.model_copy(update={"idx": i}) for i, r in enumerate(slots) if r is not None]


class Builder:
    def __init__(self, http: Http, retractions: list[RetractionRecord], seed: int) -> None:
        self.http = http
        self.rng = random.Random(seed)  # noqa: S311 (sampling, not crypto)
        pool = [
            r
            for r in retractions
            if r.nature == "Retraction"
            and r.original_doi
            and r.original_date
            and 2005 <= r.original_date.year <= 2022
        ]
        self.rng.shuffle(pool)
        self.retracted_pool = iter(pool)

    def manuscript_work(self, doi: str) -> dict[str, Any] | None:
        return self.http.get(OPENALEX, f"/works/doi:{doi}", select=WORK_SELECT)

    def retracted_refs(self, n: int) -> list[RawReference]:
        out: list[RawReference] = []
        for record in self.retracted_pool:
            body = self.http.get(CROSSREF, f"/works/{record.original_doi}")
            ref = crossref_reference(body["message"], with_doi=len(out) < n - 1) if body else None
            if ref and ref.authors:
                out.append(ref)
            if len(out) == n:
                return out
        raise RuntimeError("retracted pool exhausted")

    def fabricated_refs(self, n: int, donors: list[RawReference]) -> list[RawReference]:
        usable = [
            d for d in donors if d.title and d.venue and d.authors and len(d.title.split()) >= 6
        ]
        out: list[RawReference] = []
        while len(out) < n:
            a, b, c, d = self.rng.sample(usable, 4)
            wa, wb = (a.title or "").split(), (b.title or "").split()
            title = " ".join(wa[: len(wa) // 2] + wb[len(wb) // 2 :])
            authors = [
                PersonName(forenames=x.forenames, surname=y.surname)
                for x, y in zip(c.authors, self.rng.sample(c.authors, len(c.authors)), strict=True)
            ]
            ref = RawReference(
                idx=0,
                title=title,
                venue=d.venue,
                authors=authors[:6],
                year=self.rng.randint(2005, 2022),
                volume=str(self.rng.randint(3, 80)),
                first_page=str(self.rng.randint(1, 900)),
            )
            if len(out) == n - 1 and d.doi:
                suffix = "".join(self.rng.choices(string.ascii_lowercase + string.digits, k=10))
                fake = f"{d.doi.split('/')[0]}/rc.{ref.year}.{suffix}"
                if self.http.get(CROSSREF, f"/works/{fake}") is not None:
                    continue
                ref.doi = fake
            ref.raw_text = _raw_text(ref, with_doi=True)
            out.append(ref)
        return out

    def wrong_doi_refs(self, n: int, donors: list[RawReference]) -> list[RawReference]:
        usable = [d for d in donors if d.doi and d.title and d.raw_text]
        out: list[RawReference] = []
        for ref, other in zip(self.rng.sample(usable, n), self.rng.sample(usable, n), strict=True):
            if ref.doi == other.doi:
                continue
            text = re.sub(re.escape(ref.doi or ""), other.doi or "", ref.raw_text or "", flags=re.I)
            out.append(
                ref.model_copy(
                    update={"doi": other.doi, "pmid": None, "pmcid": None, "raw_text": text}
                )
            )
        return out

    def self_citations(
        self, work: dict[str, Any], base: list[RawReference]
    ) -> tuple[list[RawReference], str] | None:
        cited = {clean_doi(r.doi) for r in base if r.doi}
        k = math.ceil(TARGET_SHARE * len(base) / (1 - TARGET_SHARE))
        authors = [
            strip_openalex_id((a.get("author") or {}).get("id"))
            for a in work.get("authorships") or []
        ]
        for author in [a for a in reversed(authors) if a][:3]:
            body = self.http.get(
                OPENALEX,
                "/works",
                filter=f"authorships.author.id:{author},type:article,has_doi:true",
                sort="cited_by_count:desc",
                per_page="50",
                select=WORK_SELECT,
            )
            refs = [
                r
                for w in (body or {}).get("results", [])
                if (r := openalex_reference(w))
                and r.doi not in cited
                and r.doi != clean_doi(work.get("doi"))
            ]
            if len(refs) >= k:
                return refs[:k], author
        return None

    def stacked(
        self, work: dict[str, Any], base: list[RawReference]
    ) -> tuple[list[RawReference], str]:
        field = ((work.get("primary_topic") or {}).get("field") or {}).get("display_name")
        choices = sorted(s for s, f in STACKING_SOURCES.items() if f != field)
        source = self.rng.choice(choices)
        k = math.ceil(TARGET_SHARE * len(base) / (1 - TARGET_SHARE))
        body = self.http.get(
            OPENALEX,
            "/works",
            filter=f"primary_location.source.id:{source},type:article,has_doi:true",
            sample=str(k + 5),
            seed=str(self.rng.randint(1, 10**6)),
            select=WORK_SELECT,
        )
        refs = [r for w in (body or {}).get("results", []) if (r := openalex_reference(w))]
        return refs[:k], source

    def author_with_retractions(self) -> tuple[str, str] | None:
        """(manuscript DOI, author id): a non-retracted article by an author of a retracted one."""
        for record in self.retracted_pool:
            work = self.http.get(
                OPENALEX, f"/works/doi:{record.original_doi}", select="id,authorships,is_retracted"
            )
            if not work or not work.get("is_retracted"):
                continue
            for authorship in (work.get("authorships") or [])[:1]:
                author = strip_openalex_id((authorship.get("author") or {}).get("id"))
                if not author:
                    continue
                body = self.http.get(
                    OPENALEX,
                    "/works",
                    filter=f"authorships.author.id:{author},is_retracted:false,has_doi:true,type:article",
                    sort="publication_year:desc",
                    per_page="1",
                    select="id,doi",
                )
                results = (body or {}).get("results", [])
                doi = clean_doi(results[0].get("doi")) if results else None
                if doi:
                    return doi, author
        return None


def build_split(
    builder: Builder, papers: list[Paper], gold: dict[str, Any], split: Split, n: int
) -> list[SyntheticCase]:
    rng = builder.rng
    pool = [p for p in papers if p.split == split and p.doi]
    rng.shuffle(pool)
    donors = [r for p in pool for r in gold[p.pmcid].references]
    cases: list[SyntheticCase] = []
    bases: list[tuple[Paper, list[RawReference]]] = []
    for paper in pool:
        if len(bases) == n:
            break
        work = builder.manuscript_work(paper.doi or "")
        if not work or not work.get("authorships"):
            continue
        base = gold[paper.pmcid].references[:MAX_BASE_REFS]
        bases.append((paper, base))
        other = [d for d in donors if d not in base]

        injections: list[tuple[Injection, list[RawReference], str | None]] = [
            (Injection.CONTROL, [], None),
            (Injection.RETRACTED, builder.retracted_refs(RETRACTED_PER_CASE), None),
            (Injection.FABRICATED, builder.fabricated_refs(FABRICATED_PER_CASE, other), None),
            (Injection.WRONG_DOI, builder.wrong_doi_refs(WRONG_DOI_PER_CASE, other), None),
        ]
        own = builder.self_citations(work, base)
        if own:
            injections.append((Injection.SELF_CITATION, own[0], own[1]))
        stacked, source = builder.stacked(work, base)
        injections.append((Injection.JOURNAL_STACKING, stacked, source))
        for kind, extra, target in injections:
            cases.append(
                SyntheticCase(
                    case_id=f"{split.value}-{paper.pmcid}-{kind.value}",
                    split=split,
                    injection=kind,
                    base_pmcid=paper.pmcid,
                    base_count=len(base),
                    manuscript_doi=paper.doi or "",
                    injected=_insert(rng, base, extra),
                    target_id=target,
                )
            )
        log.info("%s %s: %s cases", split.value, paper.pmcid, len(cases))

    for i, (paper, base) in enumerate(bases):
        found = builder.author_with_retractions()
        if not found:
            break
        doi, author = found
        cases.append(
            SyntheticCase(
                case_id=f"{split.value}-{paper.pmcid}-author-{i}",
                split=split,
                injection=Injection.AUTHOR_RETRACTIONS,
                base_pmcid=paper.pmcid,
                base_count=len(base),
                manuscript_doi=doi,
                target_id=author,
            )
        )
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retractions", type=Path, default=Path("eval/cache/retraction_watch.csv"))
    parser.add_argument("--papers-per-split", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261215)
    parser.add_argument("--out", type=Path, default=DATASETS_DIR / SET_NAME)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if not args.retractions.exists():
        args.retractions.parent.mkdir(parents=True, exist_ok=True)
        with httpx.stream("GET", CSV_URL, follow_redirects=True, timeout=300) as r:
            r.raise_for_status()
            with args.retractions.open("wb") as f:
                for chunk in r.iter_bytes():
                    f.write(chunk)
    with args.retractions.open(encoding="utf-8", errors="replace", newline="") as f:
        retractions = list(parse_csv(f))

    papers, gold = load_set("refs-oa-200")
    http = Http()
    builder = Builder(http, retractions, args.seed)
    cases = [
        *build_split(builder, papers, gold, Split.DEV, args.papers_per_split),
        *build_split(builder, papers, gold, Split.TEST, args.papers_per_split),
    ]
    args.out.mkdir(parents=True, exist_ok=True)
    write_cases(args.out / "cases.jsonl.gz", cases)
    log.info("wrote %s cases; API calls %s", len(cases), http.calls)


if __name__ == "__main__":
    main()
