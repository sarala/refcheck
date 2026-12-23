import asyncio

import httpx
import pytest

from refcheck.cache import MemoryCache
from refcheck.resolvers import http as http_module
from refcheck.resolvers.doi_org import DoiOrgClient
from refcheck.resolvers.http import ApiError
from refcheck.resolvers.settings import load_resolution_config


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_module, "_backoff", lambda attempt, retry_after: 0.0)


def _ask(response: httpx.Response, doi: str = "10.1234/abc") -> tuple[bool, list[httpx.Request]]:
    """Asks twice, so that a second request shows a missing cache entry."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return response

    async def run() -> bool:
        config = load_resolution_config("config").doi_org
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(base_url=config.base_url, transport=transport) as http:
            client = DoiOrgClient(http, MemoryCache(), config)
            first = await client.is_registered(doi)
            assert await client.is_registered(doi) is first
            return first

    return asyncio.run(run()), requests


@pytest.mark.parametrize(
    ("status", "code", "expected"), [(200, 1, True), (200, 200, True), (404, 100, False)]
)
def test_definite_answers_are_returned_and_cached(status: int, code: int, expected: bool) -> None:
    answer, requests = _ask(httpx.Response(status, json={"responseCode": code}))
    assert answer is expected
    assert len(requests) == 1


def test_special_characters_are_escaped() -> None:
    _, [request] = _ask(httpx.Response(200, json={"responseCode": 1}), "10.1/a<b>#c?d")
    assert request.url.raw_path == b"/api/handles/10.1/a%3Cb%3E%23c%3Fd"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, text="<html>Not found</html>"),  # not the API's own answer
        httpx.Response(200, json={"responseCode": 2}),
        httpx.Response(500, json={"responseCode": 2}),
        httpx.Response(403),
    ],
)
def test_anything_else_is_an_error_not_a_verdict(response: httpx.Response) -> None:
    with pytest.raises(ApiError):
        _ask(response)
