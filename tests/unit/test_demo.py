import io
import re

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from refcheck.api.demo import client_ip
from refcheck.service_config import LimitsConfig, load_service_config
from tests.conftest import MINIMAL_PDF

FORM = {"open_access": "true"}


def _upload(client: TestClient, pdf: bytes = MINIMAL_PDF, **kwargs: object):  # type: ignore[no-untyped-def]
    return client.post(
        "/demo/checks",
        files={"file": ("paper.pdf", pdf, "application/pdf")},
        data=FORM,
        follow_redirects=False,
        **kwargs,
    )


def _limits(monkeypatch: pytest.MonkeyPatch, **values: int) -> None:
    config = load_service_config("config")
    limits = LimitsConfig(**{**config.limits.model_dump(), **values})
    changed = config.model_copy(update={"limits": limits})
    monkeypatch.setattr("refcheck.api.intake.load_service_config", lambda _: changed)


def test_upload_leads_to_the_report(client: TestClient) -> None:
    client.headers.pop("Authorization")
    assert "Check references" in client.get("/").text
    response = _upload(client)
    assert response.status_code == 303
    page = client.get(response.headers["location"])
    assert page.url.path.endswith("/report")
    assert "<h2>Flags</h2>" in page.text
    assert "script" not in page.headers["content-security-policy"]


def test_fonts_are_served_from_the_site(client: TestClient) -> None:
    page = client.get("/")
    assert "font-src 'self'" in page.headers["content-security-policy"]
    urls = re.findall(r'url\("([^"]+)"\)', page.text)
    assert urls
    for url in urls:
        font = client.get(url)
        assert font.status_code == 200
        assert "max-age" in font.headers["cache-control"]


def test_failed_check_says_so_and_stops_reloading(client: TestClient, fake_grobid) -> None:  # type: ignore[no-untyped-def]
    fake_grobid.tei = b"<not-xml"
    page = client.get(_upload(client).headers["location"])
    assert "could not be checked" in page.text
    assert "http-equiv" not in page.text
    # deploy/smoke.sh reads these two.
    assert '<li class="failed"><span>Read the PDF</span>' in page.text
    assert '<code id="error">ParseError</code>' in page.text


def test_consent_and_pdf_are_required(client: TestClient) -> None:
    files = {"file": ("p.pdf", MINIMAL_PDF, "application/pdf")}
    assert client.post("/demo/checks", files=files).status_code == 422
    assert client.post("/demo/checks", data=FORM).status_code == 422
    assert _upload(client, b"hello").status_code == 415


def test_page_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _limits(monkeypatch, max_pages=2)
    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(100, 100)
    pdf = io.BytesIO()
    writer.write(pdf)
    response = _upload(client, pdf.getvalue())
    assert response.status_code == 413
    assert "Too many pages" in response.text


@pytest.mark.parametrize(
    ("limits", "message"),
    [
        ({"checks_per_day": 1}, "daily limit"),
        ({"checks_per_month": 1}, "monthly limit"),
        ({"demo_per_ip_per_day": 1}, "papers a day per visitor"),
    ],
)
def test_caps(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, limits: dict[str, int], message: str
) -> None:
    _limits(monkeypatch, **limits)
    assert _upload(client).status_code == 303
    second = _upload(client)
    assert second.status_code == 429
    assert message in second.text


def test_address_limit_uses_the_address_cloud_run_appended(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _limits(monkeypatch, demo_per_ip_per_day=1)
    first = _upload(client, headers={"X-Forwarded-For": "1.1.1.1, 203.0.113.9"})
    spoofed = _upload(client, headers={"X-Forwarded-For": "2.2.2.2, 203.0.113.9"})
    other = _upload(client, headers={"X-Forwarded-For": "203.0.113.10"})
    assert [r.status_code for r in (first, spoofed, other)] == [303, 429, 303]
    assert client_ip.__doc__


def test_api_checks_are_not_visible_in_the_demo(client: TestClient) -> None:
    files = {"file": ("p.pdf", MINIMAL_PDF, "application/pdf")}
    check_id = client.post("/v1/checks", files=files).json()["id"]
    assert client.get(f"/demo/checks/{check_id}").status_code == 404
    assert client.get(f"/demo/checks/{check_id}/report").status_code == 404


def test_demo_checks_are_not_visible_in_the_api(client: TestClient) -> None:
    match = re.search(r"/demo/checks/(.+)", _upload(client).headers["location"])
    assert match
    assert client.get(f"/v1/checks/{match[1]}").status_code == 404
