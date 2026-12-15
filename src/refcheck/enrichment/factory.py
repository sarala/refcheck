"""Builds an Enricher with fresh HTTP clients for one job."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx

from refcheck.cache import Cache
from refcheck.checks.settings import ChecksConfig
from refcheck.enrichment.enricher import Enricher
from refcheck.resolvers.crossref import CrossrefClient
from refcheck.resolvers.factory import USER_AGENT
from refcheck.resolvers.http import ApiUsage
from refcheck.resolvers.openalex import OpenAlexClient
from refcheck.resolvers.retraction_watch import RetractionIndex
from refcheck.resolvers.settings import ResolutionConfig


class HttpEnricherFactory:
    def __init__(
        self,
        resolution: ResolutionConfig,
        checks: ChecksConfig,
        cache: Cache,
        crossref_mailto: str | None,
        openalex_api_key: str | None,
    ) -> None:
        self._resolution = resolution
        self._checks = checks
        self._cache = cache
        self._mailto = crossref_mailto
        self._api_key = openalex_api_key

    @asynccontextmanager
    async def open(self, retractions: RetractionIndex) -> AsyncIterator[Enricher]:
        cr_cfg, oa_cfg = self._resolution.crossref, self._resolution.openalex
        headers = {"User-Agent": USER_AGENT}
        async with (
            httpx.AsyncClient(
                base_url=cr_cfg.base_url, timeout=cr_cfg.timeout_seconds, headers=headers
            ) as cr_http,
            httpx.AsyncClient(
                base_url=oa_cfg.base_url, timeout=oa_cfg.timeout_seconds, headers=headers
            ) as oa_http,
        ):
            usage = ApiUsage()
            yield Enricher(
                CrossrefClient(cr_http, self._cache, cr_cfg, self._mailto, usage),
                OpenAlexClient(oa_http, self._cache, oa_cfg, self._api_key, usage),
                retractions,
                self._checks,
                usage,
                search_cost_usd=oa_cfg.search_cost_usd,
            )
