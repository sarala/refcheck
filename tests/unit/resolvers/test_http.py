import asyncio

import httpx
import pytest

from refcheck.cache import MemoryCache
from refcheck.resolvers import http as http_module
from refcheck.resolvers.http import ApiError, CachedApi, RateLimiter


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_module, "_backoff", lambda attempt, retry_after: 0.0)


def _api(handler: httpx.MockTransport, cache: MemoryCache | None = None) -> CachedApi:
    client = httpx.AsyncClient(base_url="https://api.example.org", transport=handler)
    return CachedApi("test", client, cache or MemoryCache(), 60, max_retries=2)


def _get(api: CachedApi, key: str = "k", secret: dict[str, str] | None = None) -> object:
    limiter = RateLimiter(1000, 2)
    return asyncio.run(api.get_json("lookup", "/x", {}, key, limiter, secret_params=secret))


def test_retries_then_caches() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(429 if len(calls) == 1 else 200, json={"ok": True})

    cache = MemoryCache()
    api = _api(httpx.MockTransport(handler), cache)
    assert _get(api, secret={"api_key": "placeholder"}) == {"ok": True}
    assert _get(api) == {"ok": True}
    assert len(calls) == 2
    # Secrets go on the wire but never into the cache key.
    assert calls[0].url.params["api_key"] == "placeholder"
    assert cache.get("refcheck:test:k") == '{"ok": true}'


def test_not_found_is_cached_as_none() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404)

    api = _api(httpx.MockTransport(handler))
    assert _get(api) is None and _get(api) is None
    assert calls == 1


def test_gives_up_after_max_retries() -> None:
    api = _api(httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(ApiError, match="after 3 attempts"):
        _get(api)
    assert api._usage.errors == {"test.lookup.503": 1}


def test_client_errors_are_not_retried() -> None:
    api = _api(httpx.MockTransport(lambda r: httpx.Response(400)))
    with pytest.raises(ApiError, match="returned 400"):
        _get(api)
    assert api._usage.errors == {"test.lookup.400": 1}
