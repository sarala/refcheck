"""Crossref REST API client: DOI lookup and bibliographic search."""

import hashlib
from typing import Any
from urllib.parse import quote

import httpx

from refcheck.cache import Cache
from refcheck.resolvers.http import ApiUsage, CachedApi, RateLimiter
from refcheck.resolvers.models import Candidate, Source
from refcheck.resolvers.normalize import clean_doi
from refcheck.resolvers.settings import CrossrefConfig

_SELECT = ",".join(
    [
        "DOI",
        "title",
        "author",
        "issued",
        "container-title",
        "short-container-title",
        "volume",
        "page",
        "type",
    ]
)


def _year(item: dict[str, Any]) -> int | None:
    parts = (item.get("issued") or {}).get("date-parts") or [[None]]
    year = parts[0][0] if parts and parts[0] else None
    return year if isinstance(year, int) else None


def to_candidate(item: dict[str, Any]) -> Candidate:
    authors = item.get("author") or []
    surnames = [a.get("family") or a.get("name") for a in authors]
    page = item.get("page") or ""
    return Candidate(
        sources=[Source.CROSSREF],
        doi=clean_doi(item.get("DOI")),
        title=next(iter(item.get("title") or []), None),
        author_surnames=[s for s in surnames if s],
        year=_year(item),
        venues=[*(item.get("container-title") or []), *(item.get("short-container-title") or [])],
        volume=item.get("volume"),
        first_page=page.split("-")[0] or None,
        work_type=item.get("type"),
    )


class CrossrefClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        cache: Cache,
        config: CrossrefConfig,
        mailto: str | None,
        usage: ApiUsage | None = None,
    ) -> None:
        limits = config.polite if mailto else config.public
        self._api = CachedApi(
            "crossref", http, cache, config.cache_ttl_seconds, config.max_retries, usage
        )
        self._lookup_limiter = RateLimiter(limits.lookup_rps, limits.concurrency)
        self._query_limiter = RateLimiter(limits.query_rps, limits.concurrency)
        self._polite = {"mailto": mailto} if mailto else {}

    async def lookup_doi(self, doi: str) -> Candidate | None:
        record = await self.lookup_record(doi)
        return to_candidate(record) if record else None

    async def lookup_record(self, doi: str) -> dict[str, Any] | None:
        """The full Crossref record, including `updated-by` (retractions and corrections)."""
        body = await self._api.get_json(
            "lookup",
            f"/works/{quote(doi, safe='/')}",
            {},
            cache_key=f"doi:{doi}",
            limiter=self._lookup_limiter,
            secret_params=self._polite,
        )
        message: dict[str, Any] | None = body["message"] if body else None
        return message

    async def search(self, query: str, rows: int) -> list[Candidate]:
        params = {"query.bibliographic": query, "rows": str(rows), "select": _SELECT}
        digest = hashlib.sha256(f"{rows}:{query}".encode()).hexdigest()
        body = await self._api.get_json(
            "search",
            "/works",
            params,
            cache_key=f"search:{digest}",
            limiter=self._query_limiter,
            secret_params=self._polite,
        )
        items = (body or {}).get("message", {}).get("items", [])
        return [to_candidate(item) for item in items]
