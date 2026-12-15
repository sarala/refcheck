"""Dependencies the pipeline stages need, built once per job."""

from dataclasses import dataclass
from typing import Protocol

from refcheck.config import Settings
from refcheck.parsing.grobid import GrobidClient
from refcheck.storage import LocalStorage, Storage


class PdfParser(Protocol):
    def version(self) -> str: ...
    def process_fulltext(self, pdf: bytes) -> bytes: ...


@dataclass(frozen=True)
class PipelineContext:
    storage: Storage
    parser: PdfParser | None


def build_context(settings: Settings) -> PipelineContext:
    parser = (
        GrobidClient(settings.grobid_url, settings.grobid_timeout_seconds)
        if settings.grobid_url
        else None
    )
    return PipelineContext(storage=LocalStorage(settings.storage_dir), parser=parser)
