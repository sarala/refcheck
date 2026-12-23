"""Dependencies the pipeline stages need, built once per job."""

from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol

from refcheck.cache import make_cache
from refcheck.checks.settings import ChecksConfig, load_checks_config
from refcheck.config import Settings
from refcheck.enrichment.enricher import Enricher
from refcheck.enrichment.factory import HttpEnricherFactory
from refcheck.llm.factory import LLMClient, build_llm
from refcheck.llm.match import LLMAdjudicator
from refcheck.llm.settings import load_llm_config
from refcheck.parsing.grobid import GrobidClient, google_id_token
from refcheck.parsing.models import RawReference
from refcheck.resolvers.factory import HttpResolverFactory
from refcheck.resolvers.models import ResolutionStats, ResolvedReference
from refcheck.resolvers.retraction_watch import RetractionIndex
from refcheck.resolvers.settings import load_resolution_config
from refcheck.storage import Storage, make_storage


class PdfParser(Protocol):
    def version(self) -> str: ...
    def process_fulltext(self, pdf: bytes) -> bytes: ...


class Linker(Protocol):
    async def resolve_all(
        self, refs: list[RawReference]
    ) -> tuple[list[ResolvedReference], ResolutionStats]: ...


class ResolverFactory(Protocol):
    def open(self) -> AbstractAsyncContextManager[Linker]: ...


class EnricherFactory(Protocol):
    def open(self, retractions: RetractionIndex) -> AbstractAsyncContextManager[Enricher]: ...


@dataclass(frozen=True)
class PipelineContext:
    storage: Storage
    parser: PdfParser | None
    resolver: ResolverFactory | None = None
    enricher: EnricherFactory | None = None
    checks_config: ChecksConfig | None = None
    llm: LLMClient | None = None


def build_context(settings: Settings) -> PipelineContext:
    parser = (
        GrobidClient(
            settings.grobid_url,
            settings.grobid_timeout_seconds,
            token=google_id_token if settings.grobid_auth else None,
        )
        if settings.grobid_url
        else None
    )
    redis_url = settings.redis_url.get_secret_value() if settings.redis_url else None
    api_key = settings.openalex_api_key.get_secret_value() if settings.openalex_api_key else None
    resolution = load_resolution_config(settings.config_dir)
    checks = load_checks_config(settings.config_dir)
    cache = make_cache(redis_url)
    # None without a provider key: the report is then rule-based only.
    llm = build_llm(load_llm_config(settings.config_dir), cache) if settings.llm_enabled else None
    resolver = HttpResolverFactory(
        resolution,
        cache,
        crossref_mailto=settings.crossref_mailto,
        openalex_api_key=api_key,
        adjudicator=LLMAdjudicator(llm) if llm else None,
    )
    enricher = HttpEnricherFactory(
        resolution,
        checks,
        cache,
        crossref_mailto=settings.crossref_mailto,
        openalex_api_key=api_key,
    )
    return PipelineContext(
        storage=make_storage(settings),
        parser=parser,
        resolver=resolver,
        enricher=enricher,
        checks_config=checks,
        llm=llm,
    )
