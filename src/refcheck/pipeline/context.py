"""Dependencies the pipeline stages need, built once per job."""

from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol

from refcheck.cache import make_cache
from refcheck.config import Settings
from refcheck.parsing.grobid import GrobidClient
from refcheck.parsing.models import RawReference
from refcheck.resolvers.factory import HttpResolverFactory
from refcheck.resolvers.models import ResolutionStats, ResolvedReference
from refcheck.resolvers.settings import load_resolution_config
from refcheck.storage import LocalStorage, Storage


class PdfParser(Protocol):
    def version(self) -> str: ...
    def process_fulltext(self, pdf: bytes) -> bytes: ...


class Linker(Protocol):
    async def resolve_all(
        self, refs: list[RawReference]
    ) -> tuple[list[ResolvedReference], ResolutionStats]: ...


class ResolverFactory(Protocol):
    def open(self) -> AbstractAsyncContextManager[Linker]: ...


@dataclass(frozen=True)
class PipelineContext:
    storage: Storage
    parser: PdfParser | None
    resolver: ResolverFactory | None = None


def build_context(settings: Settings) -> PipelineContext:
    parser = (
        GrobidClient(settings.grobid_url, settings.grobid_timeout_seconds)
        if settings.grobid_url
        else None
    )
    redis_url = settings.redis_url.get_secret_value() if settings.redis_url else None
    api_key = settings.openalex_api_key.get_secret_value() if settings.openalex_api_key else None
    resolver = HttpResolverFactory(
        load_resolution_config(settings.config_dir),
        make_cache(redis_url),
        crossref_mailto=settings.crossref_mailto,
        openalex_api_key=api_key,
    )
    return PipelineContext(
        storage=LocalStorage(settings.storage_dir), parser=parser, resolver=resolver
    )
