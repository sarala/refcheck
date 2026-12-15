from fastapi.testclient import TestClient

from tests.conftest import MINIMAL_PDF, FakeGrobid


def test_healthz(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


def test_readyz_without_redis(client: TestClient) -> None:
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"database": "ok", "cache": "memory"}


def test_create_check_runs_inline_to_completion(client: TestClient) -> None:
    response = client.post(
        "/v1/checks",
        files={"file": ("paper.pdf", MINIMAL_PDF, "application/pdf")},
        data={"external_id": "ms-1"},
    )
    assert response.status_code == 202
    check_id = response.json()["id"]

    fetched = client.get(f"/v1/checks/{check_id}").json()
    assert fetched["status"] == "completed"
    assert fetched["external_id"] == "ms-1"
    assert [s["stage"] for s in fetched["stages"]] == ["parse", "resolve_references"]
    assert fetched["stages"][0]["status"] == "completed"


def test_same_pdf_is_parsed_once(client: TestClient, fake_grobid: FakeGrobid) -> None:
    for _ in range(2):
        response = client.post(
            "/v1/checks", files={"file": ("p.pdf", MINIMAL_PDF, "application/pdf")}
        )
        assert client.get(f"/v1/checks/{response.json()['id']}").json()["status"] == "completed"
    assert fake_grobid.calls == 1


def test_parse_failure_marks_check_failed(client: TestClient, fake_grobid: FakeGrobid) -> None:
    fake_grobid.tei = b"<not-xml"
    response = client.post("/v1/checks", files={"file": ("p.pdf", MINIMAL_PDF, "application/pdf")})
    fetched = client.get(f"/v1/checks/{response.json()['id']}").json()
    assert fetched["status"] == "failed"
    assert fetched["stages"][0]["status"] == "failed"
    assert fetched["stages"][0]["error"] == "ParseError"


def test_rejects_non_pdf(client: TestClient) -> None:
    response = client.post("/v1/checks", files={"file": ("x.pdf", b"hello", "application/pdf")})
    assert response.status_code == 415


def test_rejects_too_large(client: TestClient) -> None:
    from refcheck.config import get_settings

    get_settings().max_upload_bytes = 10
    response = client.post("/v1/checks", files={"file": ("p.pdf", MINIMAL_PDF, "application/pdf")})
    assert response.status_code == 413


def test_idempotency_key_returns_same_check(client: TestClient) -> None:
    headers = {"Idempotency-Key": "abc-123"}
    files = {"file": ("p.pdf", MINIMAL_PDF, "application/pdf")}
    first = client.post("/v1/checks", files=files, headers=headers)
    second = client.post("/v1/checks", files=files, headers=headers)
    assert first.status_code == 202
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]


def test_unknown_check_is_404(client: TestClient) -> None:
    assert client.get("/v1/checks/does-not-exist").status_code == 404
