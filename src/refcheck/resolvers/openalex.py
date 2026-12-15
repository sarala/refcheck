"""OpenAlex API client: free singleton lookups and budgeted work search."""

import hashlib
from typing import Any
from urllib.parse import quote

import httpx

from refcheck.cache import Cache
from refcheck.resolvers.http import ApiUsage, CachedApi, RateLimiter
from refcheck.resolvers.models import Candidate, Source
from refcheck.resolvers.normalize import clean_doi, strip_openalex_id
from refcheck.resolvers.settings import OpenAlexConfig

_SELECT = "id,doi,title,authorships,publication_year,primary_location,biblio,type"


def _surname(display_name: str) -> str:
    return display_name.strip().split(" ")[-1] if display_name.strip() else ""


def to_candidate(work: dict[str, Any]) -> Candidate:
    names = [
        ((a.get("author") or {}).get("display_name") or "") for a in work.get("authorships") or []
    ]
    source = ((work.get("primary_location") or {}).get("source") or {}).get("display_name")
    biblio = work.get("biblio") or {}
    return Candidate(
        sources=[Source.OPENALEX],
        doi=clean_doi(work.get("doi")),
        openalex_id=strip_openalex_id(work.get("id")),
        title=work.get("title"),
        author_surnames=[s for s in (_surname(n) for n in names) if s],
        year=work.get("publication_year"),
        venues=[source] if source else [],
        volume=biblio.get("volume"),
        first_page=biblio.get("first_page"),
        work_type=work.get("type"),
    )


class OpenAlexBudgetExceeded(RuntimeError):
    pass


class OpenAlexClient:
    """One instance per job: `searches_left` enforces the per-job search budget."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        cache: Cache,
        config: OpenAlexConfig,
        api_key: str | None,
        usage: ApiUsage | None = None,
    ) -> None:
        self._api = CachedApi(
            "openalex", http, cache, config.cache_ttl_seconds, config.max_retries, usage
        )
        self._limiter = RateLimiter(config.rps, config.concurrency)
        self._auth = {"api_key": api_key} if api_key else {}
        self.searches_left = config.max_searches_per_job
        self.searches_used = 0

    async def lookup(self, id_kind: str, value: str) -> Candidate | None:
        """Look up a work by `doi`, `pmid` or `pmcid`. Singleton lookups are free."""
        body = await self._api.get_json(
            "lookup",
            f"/works/{id_kind}:{quote(value, safe='/')}",
            {"select": _SELECT},
            cache_key=f"{id_kind}:{value}",
            limiter=self._limiter,
            secret_params=self._auth,
        )
        return to_candidate(body) if body else None

    async def search(self, query: str, per_page: int) -> list[Candidate]:
        if self.searches_left <= 0:
            raise OpenAlexBudgetExceeded
        self.searches_left -= 1
        self.searches_used += 1
        params = {"search": query, "per_page": str(per_page), "select": _SELECT}
        digest = hashlib.sha256(f"{per_page}:{query}".encode()).hexdigest()
        body = await self._api.get_json(
            "search",
            "/works",
            params,
            cache_key=f"search:{digest}",
            limiter=self._limiter,
            secret_params=self._auth,
        )
        return [to_candidate(w) for w in (body or {}).get("results", [])]
