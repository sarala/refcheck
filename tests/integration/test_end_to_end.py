"""End-to-end tests against real Postgres, Redis and GROBID (GitHub Actions service containers).

CI sets DATABASE_URL, REDIS_URL and GROBID_URL and runs `alembic upgrade head` first.
"""

import os

import httpx
import pytest
from fastapi.testclient import TestClient

from refcheck.api.app import create_app
from refcheck.cache import RedisCache
from refcheck.parsing.grobid import GrobidClient
from refcheck.parsing.tei import parse_tei
from tests.conftest import MINIMAL_PDF

pytestmark = pytest.mark.integration


@pytest.fixture
def pg_client() -> TestClient:
    assert os.environ["DATABASE_URL"].startswith("postgresql")
    return TestClient(create_app())


FIXTURE_PDF_URL = (
    "https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0217918&type=printable"
)


@pytest.fixture(scope="module")
def open_access_pdf() -> bytes:
    response = httpx.get(FIXTURE_PDF_URL, follow_redirects=True, timeout=60)
    response.raise_for_status()
    assert response.content.startswith(b"%PDF-")
    return response.content


def test_ready_with_postgres_redis_and_grobid(pg_client: TestClient) -> None:
    assert pg_client.get("/readyz").json() == {"database": "ok", "cache": "ok", "grobid": "ok"}


def test_check_parses_real_pdf_end_to_end(pg_client: TestClient, open_access_pdf: bytes) -> None:
    created = pg_client.post(
        "/v1/checks", files={"file": ("paper.pdf", open_access_pdf, "application/pdf")}
    )
    assert created.status_code == 202
    fetched = pg_client.get(f"/v1/checks/{created.json()['id']}").json()
    assert fetched["status"] == "completed", fetched
    assert fetched["stages"][0]["stage"] == "parse"


def test_grobid_extracts_references(open_access_pdf: bytes) -> None:
    client = GrobidClient(os.environ["GROBID_URL"], timeout_seconds=180)
    parsed = parse_tei(client.process_fulltext(open_access_pdf))
    assert parsed.title
    assert len(parsed.references) > 20
    assert sum(1 for r in parsed.references if r.year) > len(parsed.references) // 2
    assert parsed.citation_contexts


def test_unparseable_pdf_fails_cleanly(pg_client: TestClient) -> None:
    created = pg_client.post(
        "/v1/checks", files={"file": ("paper.pdf", MINIMAL_PDF, "application/pdf")}
    )
    fetched = pg_client.get(f"/v1/checks/{created.json()['id']}").json()
    assert fetched["status"] == "failed"


def test_redis_cache_round_trip() -> None:
    cache = RedisCache(os.environ["REDIS_URL"])
    cache.set("refcheck:test", "ok", ttl_seconds=30)
    assert cache.get("refcheck:test") == "ok"
