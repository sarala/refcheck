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
# Fields the enrich stage reads: retraction flag, author ids, venue id and field.
_WORK_SELECT = (
    "id,doi,title,authorships,publication_year,publication_date,primary_location,"
    "primary_topic,is_retracted"
)
_LIST_SELECT = "id,doi,title,authorships,publication_year,is_retracted"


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

    async def work(self, id_kind: str, value: str) -> dict[str, Any] | None:
        """Full work record for enrichment, by `openalex`, `doi`, `pmid` or `pmcid`. Free."""
        path = f"/works/{value}" if id_kind == "openalex" else f"/works/{id_kind}:{value}"
        return await self._api.get_json(
            "work",
            quote(path, safe="/:"),
            {"select": _WORK_SELECT},
            cache_key=f"work:{id_kind}:{value}",
            limiter=self._limiter,
            secret_params=self._auth,
        )

    async def abstract(self, openalex_id: str) -> str | None:
        """Abstract text, rebuilt from OpenAlex's inverted index. Free."""
        body = await self._api.get_json(
            "work",
            f"/works/{quote(openalex_id)}",
            {"select": "id,abstract_inverted_index"},
            cache_key=f"abstract:{openalex_id}",
            limiter=self._limiter,
            secret_params=self._auth,
        )
        index: dict[str, list[int]] = (body or {}).get("abstract_inverted_index") or {}
        words = sorted((pos, word) for word, positions in index.items() for pos in positions)
        return " ".join(word for _, word in words) or None

    async def retracted_works_by_authors(self, author_ids: list[str]) -> list[dict[str, Any]]:
        """Retracted works by any of `author_ids` (one list call, up to 100 authors)."""
        ids = sorted(set(author_ids))[:100]
        if not ids:
            return []
        params = {
            "filter": f"authorships.author.id:{'|'.join(ids)},is_retracted:true",
            "per_page": "200",
            "select": _LIST_SELECT,
        }
        body = await self._api.get_json(
            "list",
            "/works",
            params,
            cache_key=f"retracted-by:{','.join(ids)}",
            limiter=self._limiter,
            secret_params=self._auth,
        )
        results: list[dict[str, Any]] = (body or {}).get("results", [])
        return results
