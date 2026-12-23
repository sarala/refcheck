"""API keys, retention, queueing, retries and logging."""

import json
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select

from refcheck.config import Settings, get_settings
from refcheck.db.models import (
    ApiClient,
    Base,
    Check,
    CheckStatus,
    DailyUsage,
    GrobidCache,
    Manuscript,
    utcnow,
)
from refcheck.db.session import get_sessionmaker, make_engine
from refcheck.jobs import main as jobs
from refcheck.observability import JsonFormatter, check_scope
from refcheck.parsing.grobid import GrobidClient, GrobidError
from refcheck.retention import purge
from refcheck.service_config import load_service_config
from refcheck.storage import LocalStorage
from refcheck.worker import dispatch
from refcheck.worker.app import create_app as create_worker
from tests.conftest import MINIMAL_PDF, FakeGrobid

FILES = {"file": ("p.pdf", MINIMAL_PDF, "application/pdf")}


def test_api_needs_a_key(client: TestClient) -> None:
    check_id = client.post("/v1/checks", files=FILES).json()["id"]
    for header in ({"Authorization": ""}, {"Authorization": "Bearer wrong"}):
        assert client.post("/v1/checks", files=FILES, headers=header).status_code == 401
        assert client.get(f"/v1/checks/{check_id}", headers=header).status_code == 401
        assert client.delete(f"/v1/checks/{check_id}", headers=header).status_code == 401


def test_clients_only_see_their_own_checks(client: TestClient) -> None:
    from refcheck.api.auth import hash_key

    check_id = client.post("/v1/checks", files=FILES, headers={"Idempotency-Key": "same"}).json()[
        "id"
    ]
    jobs(["add-client", "--name", "other", "--key-sha256", hash_key("other-client")])
    other = {"Authorization": "Bearer other-client"}
    for path in ("", "/report", "/references"):
        assert client.get(f"/v1/checks/{check_id}{path}", headers=other).status_code == 404
    second = client.post("/v1/checks", files=FILES, headers={**other, "Idempotency-Key": "same"})
    assert second.status_code == 202 and second.json()["id"] != check_id
    jobs(["revoke-client", "--name", "other"])
    assert client.get("/v1/webhook-secret", headers=other).status_code == 401


def test_client_without_llm(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from refcheck.worker import tasks

    seen: list[bool] = []
    build = tasks.build_context
    monkeypatch.setattr(tasks, "build_context", lambda s: (seen.append(s.llm_enabled), build(s))[1])
    client.post("/v1/checks", files=FILES)
    with get_sessionmaker()() as session:
        session.scalars(select(ApiClient)).one().llm_allowed = False
        session.commit()
    client.post("/v1/checks", files=FILES)
    assert seen == [True, False]


def test_delete_removes_everything(client: TestClient) -> None:
    check_id = client.post("/v1/checks", files=FILES).json()["id"]
    stored = Path(get_settings().storage_dir) / f"{check_id}.pdf"
    assert stored.exists()
    assert client.delete(f"/v1/checks/{check_id}").status_code == 204
    assert not stored.exists()
    assert client.get(f"/v1/checks/{check_id}").status_code == 404
    with get_sessionmaker()() as session:
        for table in Base.metadata.sorted_tables:
            if table.name not in ("api_clients", "daily_usage"):
                assert session.scalar(select(func.count()).select_from(table)) == 0, table.name


def test_purge_deletes_expired_and_fails_lost_checks(client: TestClient) -> None:
    old, new, lost = (client.post("/v1/checks", files=FILES).json()["id"] for _ in range(3))
    with get_sessionmaker()() as session:
        session.get_one(Manuscript, old).expires_at = utcnow() - timedelta(hours=1)
        check = session.get_one(Check, lost)
        check.status, check.created_at = CheckStatus.RUNNING, utcnow() - timedelta(days=1)
        session.commit()
        config = load_service_config("config").retention
        assert purge(session, LocalStorage(get_settings().storage_dir), config) == (1, 1)
        session.expire_all()
        assert session.get(Check, old) is None
        assert session.get_one(Check, new).status == CheckStatus.COMPLETED
        assert session.get_one(Check, lost).status == CheckStatus.FAILED
        # The same PDF is still in use, and the usage count survives the purge.
        assert session.scalar(select(func.count()).select_from(GrobidCache)) == 1
        assert session.scalar(select(DailyUsage.checks)) == 3


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> list[tuple[str, str]]:
    """Production mode with the Cloud Tasks call replaced by a list."""
    tasks: list[tuple[str, str]] = []
    settings = get_settings()
    monkeypatch.setattr(settings, "dev_inline", False)
    monkeypatch.setattr(
        dispatch, "enqueue", lambda s, queue, path, check_id: tasks.append((path, check_id))
    )
    return tasks


def test_worker_runs_queued_check(client: TestClient, queued: list[tuple[str, str]]) -> None:
    check_id = client.post("/v1/checks", files=FILES).json()["id"]
    assert queued == [("/tasks/run-check", check_id)]
    assert client.get(f"/v1/checks/{check_id}").json()["status"] == "queued"
    worker = TestClient(create_worker())
    assert worker.post("/tasks/run-check", json={"check_id": check_id}).status_code == 204
    assert client.get(f"/v1/checks/{check_id}").json()["status"] == "completed"
    assert worker.post("/tasks/run-check", json={"check_id": "gone"}).status_code == 204


def test_transient_error_is_retried_then_final(
    client: TestClient, queued: list[tuple[str, str]], fake_grobid: FakeGrobid
) -> None:
    working = fake_grobid.process_fulltext

    def busy(pdf: bytes) -> bytes:
        raise GrobidError(503)

    fake_grobid.process_fulltext = busy  # type: ignore[method-assign]
    worker = TestClient(create_worker())
    first, second = (client.post("/v1/checks", files=FILES).json()["id"] for _ in range(2))

    def run(check_id: str, retry: int) -> tuple[int, str]:
        code = worker.post(
            "/tasks/run-check",
            json={"check_id": check_id},
            headers={"X-CloudTasks-TaskRetryCount": str(retry)},
        ).status_code
        return code, client.get(f"/v1/checks/{check_id}").json()["status"]

    assert run(first, 0) == (503, "queued")
    assert run(first, 1) == (204, "failed")
    assert run(second, 0) == (503, "queued")
    fake_grobid.process_fulltext = working  # type: ignore[method-assign]
    assert run(second, 1) == (204, "completed")


def test_failed_enqueue_is_reported(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object) -> None:
        raise RuntimeError

    monkeypatch.setattr("refcheck.api.intake.dispatch_check", broken)
    assert client.post("/v1/checks", files=FILES).status_code == 503
    with get_sessionmaker()() as session:
        assert session.scalars(select(Check.status)).all() == ["failed"]


def test_task_carries_identity_token(monkeypatch: pytest.MonkeyPatch) -> None:
    created: dict[str, Any] = {}

    class FakeClient:
        def queue_path(self, *parts: str) -> str:
            return "/".join(parts)

        def create_task(self, **kwargs: Any) -> None:
            created.update(kwargs)

    monkeypatch.setattr(dispatch, "_client", FakeClient)
    settings = Settings(
        dev_inline=False,
        google_cloud_project="p",
        storage_bucket="b",
        worker_url="https://worker.example",
        tasks_service_account="tasks@example.iam",
        signing_secret="s",  # noqa: S106 (dummy)
    )
    dispatch.enqueue(settings, "q", "/tasks/run-check", "abc")
    assert created["parent"] == "p/us-central1/q"
    request = created["task"].http_request
    assert request.url == "https://worker.example/tasks/run-check"
    assert json.loads(request.body) == {"check_id": "abc"}
    assert request.oidc_token.audience == "https://worker.example"


def test_production_mode_needs_its_settings() -> None:
    with pytest.raises(ValidationError, match="STORAGE_BUCKET"):
        Settings(dev_inline=False, storage_bucket=None)


def test_postgres_urls_use_psycopg3() -> None:
    engine = make_engine("postgresql://localhost/x?sslmode=require")
    assert engine.url.drivername == "postgresql+psycopg"


def test_grobid_client_sends_identity_token(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def post(url: str, **kwargs: Any) -> httpx.Response:
        seen.append(kwargs["headers"]["Authorization"])
        return httpx.Response(200, content=b"<TEI/>")

    monkeypatch.setattr(httpx, "post", post)
    client = GrobidClient("https://grobid.example/", token=lambda audience: f"for {audience}")
    assert client.process_fulltext(MINIMAL_PDF) == b"<TEI/>"
    assert seen == ["Bearer for https://grobid.example"]


def test_json_logs_carry_the_check_id_but_no_exception_text() -> None:
    try:
        raise ValueError("sentence from a manuscript")
    except ValueError as exc:
        record = logging.makeLogRecord(
            {"msg": "boom", "levelname": "ERROR", "exc_info": (type(exc), exc, exc.__traceback__)}
        )
    with check_scope("abc"):
        line = JsonFormatter("p").format(record)
    entry = json.loads(line)
    assert entry["check_id"] == "abc" and entry["error"] == "ValueError" and entry["stack"]
    assert "manuscript" not in line


def test_httpx_does_not_log_urls(client: TestClient) -> None:
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
