"""Builds a ReferenceLinker with fresh HTTP clients for one job."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx

from refcheck.cache import Cache
from refcheck.resolvers.crossref import CrossrefClient
from refcheck.resolvers.doi_org import DoiOrgClient
from refcheck.resolvers.http import ApiUsage
from refcheck.resolvers.linker import Adjudicator, ReferenceLinker
from refcheck.resolvers.openalex import OpenAlexClient
from refcheck.resolvers.settings import ResolutionConfig

USER_AGENT = "refcheck/0.1 (+https://github.com/sarala/refcheck)"


class HttpResolverFactory:
    def __init__(
        self,
        config: ResolutionConfig,
        cache: Cache,
        crossref_mailto: str | None,
        openalex_api_key: str | None,
        adjudicator: Adjudicator | None = None,
    ) -> None:
        self._config = config
        self._cache = cache
        self._mailto = crossref_mailto
        self._api_key = openalex_api_key
        self._adjudicator = adjudicator

    @asynccontextmanager
    async def open(self) -> AsyncIterator[ReferenceLinker]:
        cr_cfg, oa_cfg = self._config.crossref, self._config.openalex
        doi_cfg = self._config.doi_org
        headers = {"User-Agent": USER_AGENT}
        async with (
            httpx.AsyncClient(
                base_url=cr_cfg.base_url, timeout=cr_cfg.timeout_seconds, headers=headers
            ) as cr_http,
            httpx.AsyncClient(
                base_url=oa_cfg.base_url, timeout=oa_cfg.timeout_seconds, headers=headers
            ) as oa_http,
            httpx.AsyncClient(
                base_url=doi_cfg.base_url, timeout=doi_cfg.timeout_seconds, headers=headers
            ) as doi_http,
        ):
            usage = ApiUsage()
            yield ReferenceLinker(
                CrossrefClient(cr_http, self._cache, cr_cfg, self._mailto, usage),
                OpenAlexClient(oa_http, self._cache, oa_cfg, self._api_key, usage),
                DoiOrgClient(doi_http, self._cache, doi_cfg, usage),
                self._config,
                usage,
                self._adjudicator,
            )
