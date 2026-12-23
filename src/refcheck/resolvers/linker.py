"""Links parsed references to Crossref and OpenAlex records (SPEC section 6).

Decision order for each reference:
1. Exact identifiers (DOI, PMID, PMCID, arXiv). Accept only if the record's metadata agrees.
   A DOI in neither index is looked up at doi.org, which knows every registered DOI.
2. Otherwise search Crossref and OpenAlex, merge and deduplicate the top candidates.
3. Score every candidate and apply the accept, floor and margin thresholds from config.
4. If the result is ambiguous and an adjudicator is configured, let it pick a candidate or none.
Every candidate, its features and the decision path are kept for the report and eval.
"""

import asyncio
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Protocol

from refcheck.parsing.models import RawReference
from refcheck.resolvers.http import ApiError, ApiUsage
from refcheck.resolvers.models import (
    Adjudication,
    Candidate,
    MatchStatus,
    Method,
    ResolutionStats,
    ResolvedReference,
    ScoredCandidate,
)
from refcheck.resolvers.normalize import clean_doi, title_similarity
from refcheck.resolvers.openalex import OpenAlexBudgetExceeded
from refcheck.resolvers.scoring import compute_features, score
from refcheck.resolvers.settings import ResolutionConfig

MAX_STORED_CANDIDATES = 10
MAX_QUERY_CHARS = 400

_Lookup = Callable[[], Awaitable[Candidate | None]]


class CrossrefLike(Protocol):
    async def lookup_doi(self, doi: str) -> Candidate | None: ...
    async def search(self, query: str, rows: int) -> list[Candidate]: ...


class OpenAlexLike(Protocol):
    searches_used: int
    searches_left: int

    async def lookup(self, id_kind: str, value: str) -> Candidate | None: ...
    async def search(self, query: str, per_page: int) -> list[Candidate]: ...


class DoiRegistry(Protocol):
    async def is_registered(self, doi: str) -> bool: ...


class Adjudicator(Protocol):
    @property
    def max_candidates(self) -> int: ...
    async def pick(self, ref: RawReference, candidates: list[Candidate]) -> Adjudication: ...


def merge(candidates: list[Candidate]) -> list[Candidate]:
    """Deduplicate by DOI (else OpenAlex id). Crossref metadata wins; ids and venues combine."""
    merged: dict[str, Candidate] = {}
    for cand in candidates:
        existing = merged.get(cand.key)
        if existing is None:
            merged[cand.key] = cand.model_copy(deep=True)
            continue
        existing.sources = sorted({*existing.sources, *cand.sources})
        existing.openalex_id = existing.openalex_id or cand.openalex_id
        existing.venues = list(dict.fromkeys([*existing.venues, *cand.venues]))
        for field in ("title", "year", "volume", "first_page", "work_type"):
            if getattr(existing, field) is None:
                setattr(existing, field, getattr(cand, field))
        if not existing.author_surnames:
            existing.author_surnames = cand.author_surnames
    return list(merged.values())


def _bibliographic_query(ref: RawReference) -> str | None:
    if ref.raw_text:
        return ref.raw_text[:MAX_QUERY_CHARS]
    parts = [
        " ".join(a.surname for a in ref.authors[:3] if a.surname),
        ref.title or "",
        ref.venue or "",
        str(ref.year or ""),
    ]
    query = " ".join(p for p in parts if p).strip()
    return query[:MAX_QUERY_CHARS] if ref.title and query else None


def _same_work(a: Candidate, b: Candidate) -> bool:
    """A DOI-less record with the same title and year is a duplicate, not a rival."""
    if a.doi and b.doi:
        return a.doi == b.doi
    if not (a.title and b.title) or a.year != b.year:
        return False
    return title_similarity(a.title, b.title) >= 0.9


class ReferenceLinker:
    def __init__(
        self,
        crossref: CrossrefLike,
        openalex: OpenAlexLike,
        doi_registry: DoiRegistry,
        config: ResolutionConfig,
        usage: ApiUsage | None = None,
        adjudicator: Adjudicator | None = None,
    ) -> None:
        self._adjudicator = adjudicator
        self._usage = usage or ApiUsage()
        self._crossref = crossref
        self._openalex = openalex
        self._doi_registry = doi_registry
        self._cfg = config
        self._budget_exhausted = False

    async def resolve_all(
        self, refs: list[RawReference]
    ) -> tuple[list[ResolvedReference], ResolutionStats]:
        resolved = list(await asyncio.gather(*(self.resolve(r) for r in refs)))
        stats = ResolutionStats(
            total=len(resolved),
            matched=sum(r.status == MatchStatus.MATCHED for r in resolved),
            ambiguous=sum(r.status == MatchStatus.AMBIGUOUS for r in resolved),
            unresolved=sum(r.status == MatchStatus.UNRESOLVED for r in resolved),
            openalex_searches=self._openalex.searches_used,
            openalex_budget_exhausted=self._budget_exhausted,
            api_calls=dict(self._usage.network),
            cache_hits=dict(self._usage.cache_hits),
            api_errors=dict(self._usage.errors),
            openalex_cost_usd=round(
                self._usage.network.get("openalex.search", 0) * self._cfg.openalex.search_cost_usd,
                4,
            ),
        )
        return resolved, stats

    async def resolve(self, ref: RawReference) -> ResolvedReference:
        path: list[str] = []
        registered: bool | None = None
        scored: list[ScoredCandidate] = []

        for method, lookup in self._identifier_lookups(ref):
            try:
                cand = await lookup()
            except ApiError:
                path.append(f"{method}: lookup failed")
                continue
            if cand is None:
                path.append(f"{method}: identifier not found")
                if method == Method.DOI:
                    registered = await self._ask_doi_org(clean_doi(ref.doi) or "", path)
                continue
            sc = self._score(ref, cand, method)
            scored.append(sc)
            if self._verified(sc):
                path.append(f"{method}: found, metadata agrees (score {sc.score})")
                await self._fill_openalex_id(sc.candidate, path)
                return ResolvedReference(
                    idx=ref.idx,
                    status=MatchStatus.MATCHED,
                    method=method,
                    doi=sc.candidate.doi,
                    openalex_id=sc.candidate.openalex_id,
                    doi_registered=registered,
                    # A confirmed identifier halves the remaining doubt of the metadata score.
                    confidence=round(1 - (1 - sc.score) / 2, 4),
                    candidates=scored,
                    decision_path=path,
                )
            path.append(f"{method}: found, metadata disagrees (score {sc.score})")

        found = await self._search(ref, path)
        known = {s.candidate.key for s in scored}
        scored += [self._score(ref, c, Method.SEARCH) for c in found if c.key not in known]
        scored.sort(key=lambda s: s.score, reverse=True)
        # The record behind a cited identifier is always kept: C2 needs it to report a mismatch.
        top, rest = scored[:MAX_STORED_CANDIDATES], scored[MAX_STORED_CANDIDATES:]
        scored = top + [s for s in rest if s.via != Method.SEARCH]
        resolved = await self._decide(ref, scored, path)
        return resolved.model_copy(update={"doi_registered": registered})

    def _identifier_lookups(self, ref: RawReference) -> list[tuple[Method, _Lookup]]:
        lookups: list[tuple[Method, _Lookup]] = []
        doi = clean_doi(ref.doi)
        if doi:
            lookups.append((Method.DOI, partial(self._lookup_doi, doi)))
        if ref.pmid:
            lookups.append((Method.PMID, partial(self._openalex.lookup, "pmid", ref.pmid)))
        if ref.pmcid:
            lookups.append(
                (Method.PMCID, partial(self._openalex.lookup, "pmcid", ref.pmcid.upper()))
            )
        if ref.arxiv_id:
            arxiv_doi = f"10.48550/arxiv.{ref.arxiv_id.lower().removeprefix('arxiv:')}"
            lookups.append((Method.ARXIV, partial(self._openalex.lookup, "doi", arxiv_doi)))
        return lookups

    async def _lookup_doi(self, doi: str) -> Candidate | None:
        # Crossref first; OpenAlex also covers DataCite DOIs (datasets, arXiv, Zenodo).
        cand = await self._crossref.lookup_doi(doi)
        return cand if cand is not None else await self._openalex.lookup("doi", doi)

    async def _ask_doi_org(self, doi: str, path: list[str]) -> bool | None:
        try:
            registered = await self._doi_registry.is_registered(doi)
        except ApiError:
            path.append("doi.org: lookup failed")
            return None
        path.append(f"doi.org: {'registered' if registered else 'not registered'}")
        return registered

    def _score(self, ref: RawReference, cand: Candidate, via: Method) -> ScoredCandidate:
        features = compute_features(ref, cand, self._cfg.scoring)
        return ScoredCandidate(
            candidate=cand, features=features, score=score(features, self._cfg.scoring), via=via
        )

    def _verified(self, sc: ScoredCandidate) -> bool:
        # With no title to compare, author/year agreement alone cannot confirm the identifier.
        title_ok = sc.features.title is not None and sc.features.title >= 0.5
        return title_ok and sc.score >= self._cfg.scoring.doi_verify

    async def _search(self, ref: RawReference, path: list[str]) -> list[Candidate]:
        k = self._cfg.candidates.per_source
        crossref_query = _bibliographic_query(ref)
        openalex_query = (ref.title or ref.raw_text or "")[:MAX_QUERY_CHARS].strip()
        if not crossref_query and not openalex_query:
            path.append("search: skipped, no title or reference text")
            return []

        async def crossref() -> list[Candidate]:
            if not crossref_query:
                return []
            try:
                return await self._crossref.search(crossref_query, k)
            except ApiError:
                path.append("search: crossref failed")
                return []

        async def openalex() -> list[Candidate]:
            if not openalex_query:
                return []
            try:
                return await self._openalex.search(openalex_query, k)
            except OpenAlexBudgetExceeded:
                self._budget_exhausted = True
                path.append("search: openalex skipped, per-job budget used")
            except ApiError:
                path.append("search: openalex failed")
            return []

        cr, oa = await asyncio.gather(crossref(), openalex())
        merged = merge([*cr, *oa])
        path.append(f"search: {len(cr)} crossref + {len(oa)} openalex -> {len(merged)} candidates")
        return merged

    async def _decide(
        self, ref: RawReference, scored: list[ScoredCandidate], path: list[str]
    ) -> ResolvedReference:
        cfg = self._cfg.scoring
        method = Method.SEARCH if scored else Method.NONE
        if not scored or scored[0].score < cfg.floor:
            top = scored[0].score if scored else 0.0
            path.append(f"decision: unresolved, top score {top} below floor {cfg.floor}")
            return ResolvedReference(
                idx=ref.idx,
                status=MatchStatus.UNRESOLVED,
                method=method,
                confidence=top,
                candidates=scored,
                decision_path=path,
            )

        best = scored[0]
        rivals = [s for s in scored[1:] if not _same_work(best.candidate, s.candidate)]
        runner_up = rivals[0].score if rivals else 0.0
        f = best.features
        # Year agreement alone is too common to confirm a title match.
        corroborated = any(
            v is not None and v >= 0.5 for v in (f.first_author, f.venue, f.volume_pages)
        )
        status = MatchStatus.AMBIGUOUS
        if best.score < cfg.accept:
            path.append(f"decision: ambiguous, top score {best.score} below accept {cfg.accept}")
        elif best.score - runner_up < cfg.min_margin:
            path.append(f"decision: ambiguous, margin {best.score - runner_up:.4f} too small")
        elif not corroborated:
            path.append("decision: ambiguous, no author, venue or pages to confirm the title")
        else:
            status = MatchStatus.MATCHED
            path.append(f"decision: matched {best.candidate.key} (score {best.score})")
        if status == MatchStatus.AMBIGUOUS:
            picked = await self._adjudicate(ref, best, rivals, path)
            if picked is not None:
                status, best = MatchStatus.MATCHED, picked
        if status == MatchStatus.MATCHED:
            await self._fill_openalex_id(best.candidate, path)

        matched = status == MatchStatus.MATCHED
        return ResolvedReference(
            idx=ref.idx,
            status=status,
            method=best.via if matched else method,
            doi=best.candidate.doi if matched else None,
            openalex_id=best.candidate.openalex_id if matched else None,
            confidence=best.score,
            candidates=scored,
            decision_path=path,
        )

    async def _adjudicate(
        self,
        ref: RawReference,
        best: ScoredCandidate,
        rivals: list[ScoredCandidate],
        path: list[str],
    ) -> ScoredCandidate | None:
        if self._adjudicator is None:
            return None
        options = [best, *rivals][: self._adjudicator.max_candidates]
        verdict = await self._adjudicator.pick(ref, [s.candidate for s in options])
        if not verdict.available:
            path.append("adjudication: unavailable")
            return None
        if verdict.choice is None:
            path.append("adjudication: none of the candidates")
            return None
        picked = options[verdict.choice]
        path.append(f"adjudication: matched {picked.candidate.key} (score {picked.score})")
        return picked

    async def _fill_openalex_id(self, cand: Candidate, path: list[str]) -> None:
        if cand.openalex_id or not cand.doi:
            return
        try:
            work = await self._openalex.lookup("doi", cand.doi)
        except ApiError:
            path.append("openalex id: lookup failed")
            return
        if work is not None:
            cand.openalex_id = work.openalex_id
            if "openalex" not in cand.sources:
                cand.sources = sorted({*cand.sources, *work.sources})
