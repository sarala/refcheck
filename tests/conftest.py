from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from refcheck.api.app import create_app
from refcheck.api.auth import hash_key
from refcheck.checks.settings import load_checks_config
from refcheck.config import Settings, get_settings
from refcheck.db.models import ApiClient
from refcheck.db.session import get_engine, get_sessionmaker
from refcheck.enrichment.models import Enrichment, ManuscriptProfile
from refcheck.parsing.models import ParsedManuscript, RawReference
from refcheck.pipeline.context import PipelineContext
from refcheck.resolvers.models import MatchStatus, Method, ResolutionStats, ResolvedReference
from refcheck.resolvers.retraction_watch import RetractionIndex
from refcheck.storage import LocalStorage

API_KEY = "unit-test-client"
MINIMAL_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
MINIMAL_TEI = (Path(__file__).parent / "fixtures" / "tei" / "minimal.tei.xml").read_bytes()


class FakeGrobid:
    """Stands in for GROBID in unit tests: returns a saved TEI fixture."""

    def __init__(self, tei: bytes = MINIMAL_TEI) -> None:
        self.tei = tei
        self.calls = 0

    def version(self) -> str:
        return "fake"

    def process_fulltext(self, pdf: bytes) -> bytes:
        self.calls += 1
        return self.tei


class FakeLinker:
    """Stands in for the Crossref/OpenAlex linker: every reference comes back unresolved."""

    def __init__(self) -> None:
        self.calls = 0

    async def resolve_all(
        self, refs: list[RawReference]
    ) -> tuple[list[ResolvedReference], ResolutionStats]:
        self.calls += 1
        resolved = [
            ResolvedReference(
                idx=r.idx, status=MatchStatus.UNRESOLVED, method=Method.NONE, confidence=0.0
            )
            for r in refs
        ]
        return resolved, ResolutionStats(total=len(refs), unresolved=len(refs))


class FakeResolverFactory:
    def __init__(self) -> None:
        self.linker = FakeLinker()

    @asynccontextmanager
    async def open(self) -> AsyncIterator[FakeLinker]:
        yield self.linker


class FakeEnricher:
    """Stands in for the enrich stage: no retraction notices, no author ids."""

    async def enrich(
        self, manuscript: ParsedManuscript, resolved: list[ResolvedReference]
    ) -> Enrichment:
        return Enrichment(manuscript=ManuscriptProfile(doi=manuscript.doi, title=manuscript.title))


class FakeEnricherFactory:
    @asynccontextmanager
    async def open(self, retractions: RetractionIndex) -> AsyncIterator[FakeEnricher]:
        yield FakeEnricher()


def _reset_caches() -> None:
    get_settings.cache_clear()
    get_engine.cache_clear()


@pytest.fixture
def fake_grobid(monkeypatch: pytest.MonkeyPatch) -> FakeGrobid:
    fake = FakeGrobid()

    def build(settings: Settings) -> PipelineContext:
        return PipelineContext(
            storage=LocalStorage(settings.storage_dir),
            parser=fake,
            resolver=FakeResolverFactory(),
            enricher=FakeEnricherFactory(),
            checks_config=load_checks_config("config"),
        )

    monkeypatch.setattr("refcheck.worker.tasks.build_context", build)
    return fake


@pytest.fixture
def client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_grobid: FakeGrobid
) -> Iterator[TestClient]:
    """App wired to a throwaway SQLite database, migrated with Alembic."""
    from alembic import command
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("DEV_INLINE", "1")
    monkeypatch.setenv("SIGNING_SECRET", "unit-test-signing")
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("GROBID_URL", raising=False)
    _reset_caches()
    command.upgrade(Config("alembic.ini"), "head")
    with get_sessionmaker()() as session:
        session.add(ApiClient(name="test", key_hash=hash_key(API_KEY)))
        session.commit()
    headers = {"Authorization": f"Bearer {API_KEY}"}
    with TestClient(create_app(), headers=headers) as test_client:
        yield test_client
    get_engine().dispose()
    _reset_caches()
