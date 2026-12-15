"""End-to-end test against real Postgres and Redis (GitHub Actions service containers).

CI sets DATABASE_URL and REDIS_URL and runs `alembic upgrade head` first.
"""

import os

import pytest
from fastapi.testclient import TestClient

from refcheck.api.app import create_app
from refcheck.cache import RedisCache
from tests.conftest import MINIMAL_PDF

pytestmark = pytest.mark.integration


@pytest.fixture
def pg_client() -> TestClient:
    assert os.environ["DATABASE_URL"].startswith("postgresql")
    return TestClient(create_app())


def test_ready_with_postgres_and_redis(pg_client: TestClient) -> None:
    assert pg_client.get("/readyz").json() == {"database": "ok", "cache": "ok"}


def test_check_completes_end_to_end(pg_client: TestClient) -> None:
    created = pg_client.post(
        "/v1/checks", files={"file": ("paper.pdf", MINIMAL_PDF, "application/pdf")}
    )
    assert created.status_code == 202
    fetched = pg_client.get(f"/v1/checks/{created.json()['id']}").json()
    assert fetched["status"] == "completed"
    assert fetched["stages"][0]["stage"] == "noop"


def test_redis_cache_round_trip() -> None:
    cache = RedisCache(os.environ["REDIS_URL"])
    cache.set("refcheck:test", "ok", ttl_seconds=30)
    assert cache.get("refcheck:test") == "ok"
