"""doi.org client: is a DOI registered with any agency (Crossref, DataCite, mEDRA, ...)?"""

from urllib.parse import quote

import httpx

from refcheck.cache import Cache
from refcheck.resolvers.http import ApiError, ApiUsage, CachedApi, RateLimiter
from refcheck.resolvers.settings import DoiOrgConfig

# Response codes of the proxy's REST API (DOI Handbook, "DOI Proxy REST API").
_FOUND = frozenset({1, 200})  # 200: the DOI exists but its record has no values
_NOT_FOUND = 100


class DoiOrgClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        cache: Cache,
        config: DoiOrgConfig,
        usage: ApiUsage | None = None,
    ) -> None:
        self._api = CachedApi(
            "doi_org", http, cache, config.cache_ttl_seconds, config.max_retries, usage
        )
        self._limiter = RateLimiter(config.rps, config.concurrency)

    async def is_registered(self, doi: str) -> bool:
        """Raises ApiError unless doi.org gives a definite answer."""
        body = await self._api.get_json(
            "lookup",
            f"/api/handles/{quote(doi, safe='/')}",
            {},
            cache_key=f"doi:{doi}",
            limiter=self._limiter,
            json_404=True,
        )
        code = (body or {}).get("responseCode")
        if code in _FOUND:
            return True
        if code == _NOT_FOUND:
            return False
        raise ApiError(f"doi_org lookup returned response code {code}")
