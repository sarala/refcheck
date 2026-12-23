"""End-to-end tests against real Postgres, Redis and GROBID (GitHub Actions service containers).

CI sets DATABASE_URL, REDIS_URL and GROBID_URL and runs `alembic upgrade head` first.
Resolution tests call the live Crossref and OpenAlex APIs.
"""

import asyncio
import os

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from refcheck.api.app import create_app
from refcheck.api.auth import hash_key
from refcheck.cache import RedisCache
from refcheck.config import get_settings
from refcheck.db.models import ApiClient, Reference
from refcheck.db.session import get_sessionmaker
from refcheck.parsing.grobid import GrobidClient
from refcheck.parsing.models import RawReference
from refcheck.parsing.tei import parse_tei
from refcheck.pipeline.context import build_context
from refcheck.resolvers.models import ResolvedReference
from tests.conftest import API_KEY, MINIMAL_PDF

pytestmark = pytest.mark.integration


@pytest.fixture
def pg_client() -> TestClient:
    assert os.environ["DATABASE_URL"].startswith("postgresql")
    with get_sessionmaker()() as session:
        if session.scalar(select(ApiClient).where(ApiClient.name == "ci")) is None:
            session.add(ApiClient(name="ci", key_hash=hash_key(API_KEY)))
            session.commit()
    return TestClient(create_app(), headers={"Authorization": f"Bearer {API_KEY}"})


FIXTURE_DOI = "10.1371/journal.pone.0217918"
# PDFs come from the PMC open access dataset on AWS, so publisher outages do not fail CI.
PMC_S3 = "https://pmc-oa-opendata.s3.amazonaws.com"
FIXTURE_PDF_URL = f"{PMC_S3}/PMC6563977.1/PMC6563977.1.pdf"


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
    assert [s["stage"] for s in fetched["stages"]] == [
        "parse",
        "resolve_references",
        "enrich",
        "checks",
        "llm_review",
        "report",
    ]

    with get_sessionmaker()() as session:
        rows = session.scalars(
            select(Reference).where(Reference.check_id == created.json()["id"])
        ).all()
    assert len(rows) > 20
    assert sum(r.status == "matched" for r in rows) >= 0.7 * len(rows)
    assert all(0 <= r.confidence <= 1 and r.decision_path for r in rows)


async def _resolve(refs: list[RawReference]) -> list[ResolvedReference]:
    resolver = build_context(get_settings()).resolver
    assert resolver is not None
    async with resolver.open() as linker:
        resolved, _ = await linker.resolve_all(refs)
    return resolved


RETRACTED_CITATION_PDF = f"{PMC_S3}/PMC9295990.1/PMC9295990.1.pdf"


def test_report_flags_known_retracted_citation(pg_client: TestClient) -> None:
    """PLOS ONE 10.1371/journal.pone.0270872 cites Wakefield et al. 1998, retracted in 2010."""
    from pathlib import Path

    from refcheck.resolvers.retraction_watch import load_into_db, parse_csv

    sample = Path(__file__).parents[1] / "fixtures" / "retraction_watch_sample.csv"
    with get_sessionmaker()() as session, sample.open(encoding="utf-8", newline="") as f:
        load_into_db(session, parse_csv(f))

    pdf = httpx.get(RETRACTED_CITATION_PDF, follow_redirects=True, timeout=60)
    pdf.raise_for_status()
    created = pg_client.post(
        "/v1/checks", files={"file": ("paper.pdf", pdf.content, "application/pdf")}
    )
    check_id = created.json()["id"]
    assert pg_client.get(f"/v1/checks/{check_id}").json()["status"] == "completed"

    report = pg_client.get(f"/v1/checks/{check_id}/report").json()
    c1 = [f for f in report["flags"] if f["code"] == "retracted_reference"]
    wakefield = [
        f
        for f in c1
        if any("10.1016/s0140-6736(97)11096-0" in (e["url"] or "") for e in f["evidence"])
    ]
    assert wakefield, report["flags"]
    assert wakefield[0]["severity"] == "high"
    assert "Retraction Watch" in wakefield[0]["details"]["sources"]
    html = pg_client.get(f"/v1/checks/{check_id}/report?format=html")
    assert "10.1016/s0140-6736(10)60175-4" in html.text


def test_resolution_agrees_with_publisher_deposited_dois(open_access_pdf: bytes) -> None:
    """Compares matches with the reference DOIs the publisher deposited in Crossref."""
    deposited = httpx.get(f"https://api.crossref.org/works/{FIXTURE_DOI}", timeout=30)
    deposited.raise_for_status()
    gold = {r["DOI"].lower() for r in deposited.json()["message"]["reference"] if "DOI" in r}

    client = GrobidClient(os.environ["GROBID_URL"], timeout_seconds=180)
    refs = parse_tei(client.process_fulltext(open_access_pdf)).references
    found = {r.doi for r in asyncio.run(_resolve(refs)) if r.doi}

    precision = len(found & gold) / len(found)
    recall = len(found & gold) / len(gold)
    print(f"resolution vs deposited DOIs: precision={precision:.2f} recall={recall:.2f}")
    assert precision >= 0.85
    assert recall >= 0.7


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
