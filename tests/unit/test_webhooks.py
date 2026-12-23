import hashlib
import hmac
import json
import socket
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from refcheck import webhooks
from refcheck.webhooks import WebhookError, resolve_public, validate_callback_url
from tests.conftest import MINIMAL_PDF

FILES = {"file": ("p.pdf", MINIMAL_PDF, "application/pdf")}
CALLBACK = "https://client.example/hook?x=1"


@pytest.mark.parametrize(
    "url",
    [
        "http://client.example/hook",
        "https://user:pw@client.example/",
        "https://client.example:8443/",
        "https:///nohost",
        "ftp://client.example",
    ],
)
def test_callback_url_is_validated(client: TestClient, url: str) -> None:
    with pytest.raises(ValueError, match="callback_url"):
        validate_callback_url(url)
    response = client.post("/v1/checks", files=FILES, data={"callback_url": url})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "169.254.169.254",
        "::1",
        "::ffff:10.0.0.5",
        "64:ff9b::a00:5",
        "fd00::1",
        "0.0.0.0",  # noqa: S104 (a rejected address, nothing binds to it)
        "224.0.0.1",
    ],
)
def test_private_addresses_are_refused(monkeypatch: pytest.MonkeyPatch, address: str) -> None:
    # One public answer next to a private one must not be enough.
    infos = [(0, 0, 0, "", ("93.184.216.34", 443)), (0, 0, 0, "", (address, 443))]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: infos)
    with pytest.raises(WebhookError, match="public"):
        resolve_public("client.example")


class Receiver:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status)


@pytest.fixture
def receiver(monkeypatch: pytest.MonkeyPatch) -> Receiver:
    fake = Receiver()
    real = httpx.Client

    def build(**kwargs: Any) -> httpx.Client:
        return real(transport=httpx.MockTransport(fake), **kwargs)

    monkeypatch.setattr(webhooks.httpx, "Client", build)
    monkeypatch.setattr(webhooks, "resolve_public", lambda host: "93.184.216.34")
    return fake


def test_signed_webhook_on_completion(client: TestClient, receiver: Receiver) -> None:
    created = client.post(
        "/v1/checks", files=FILES, data={"callback_url": CALLBACK, "external_id": "ms-1"}
    ).json()
    assert client.get(f"/v1/checks/{created['id']}").json()["webhook_status"] == "delivered"

    request = receiver.requests[0]
    assert str(request.url) == "https://93.184.216.34/hook?x=1"
    assert request.headers["host"] == "client.example"
    assert request.extensions["sni_hostname"] == "client.example"
    payload = json.loads(request.content)
    assert payload["event"] == "check.completed" and payload["external_id"] == "ms-1"
    assert payload["summary"]["references"] == 2

    secret = client.get("/v1/webhook-secret").json()["secret"]
    timestamp, signature = (
        part.split("=", 1)[1] for part in request.headers["RefCheck-Signature"].split(",")
    )
    signed = f"{timestamp}.".encode() + request.content
    assert signature == hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()


def test_rejected_webhook_is_marked_failed(client: TestClient, receiver: Receiver) -> None:
    receiver.status = 302  # redirects are not followed
    created = client.post("/v1/checks", files=FILES, data={"callback_url": CALLBACK}).json()
    fetched = client.get(f"/v1/checks/{created['id']}").json()
    assert fetched["status"] == "completed" and fetched["webhook_status"] == "failed"
    assert len(receiver.requests) == 1
