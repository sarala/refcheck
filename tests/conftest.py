from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from refcheck.api.app import create_app
from refcheck.config import get_settings
from refcheck.db.session import get_engine

MINIMAL_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _reset_caches() -> None:
    get_settings.cache_clear()
    get_engine.cache_clear()


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """App wired to a throwaway SQLite database, migrated with Alembic."""
    from alembic import command
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("DEV_INLINE", "1")
    monkeypatch.delenv("REDIS_URL", raising=False)
    _reset_caches()
    command.upgrade(Config("alembic.ini"), "head")
    with TestClient(create_app()) as test_client:
        yield test_client
    get_engine().dispose()
    _reset_caches()
