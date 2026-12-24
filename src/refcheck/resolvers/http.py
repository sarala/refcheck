"""Shared HTTP plumbing for resolver clients: caching, rate limiting and retries.

Logs record the source, route kind, status, latency and cache hits, never query text,
because queries are built from manuscript content.
"""

import asyncio
import json
import logging
import random
import time
from typing import Any

import httpx

from refcheck.cache import Cache
from refcheck.observability import span

log = logging.getLogger(__name__)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class RateLimiter:
    """Spaces request starts at least 1/rps seconds apart and caps concurrency."""

    def __init__(self, rps: float, concurrency: int) -> None:
        self._interval = 1.0 / rps
        self._next = 0.0
        self._lock = asyncio.Lock()
        self._slots = asyncio.Semaphore(concurrency)

    async def __aenter__(self) -> None:
        await self._slots.acquire()
        async with self._lock:
            now = time.monotonic()
            wait = self._next - now
            self._next = max(now, self._next) + self._interval
        if wait > 0:
            await asyncio.sleep(wait)

    async def __aexit__(self, *exc: object) -> None:
        self._slots.release()


class ApiError(RuntimeError):
    pass


class ApiUsage:
    """Counts network calls and cache hits per `source.kind`, for cost and eval reports."""

    def __init__(self) -> None:
        self.network: dict[str, int] = {}
        self.cache_hits: dict[str, int] = {}
        self.errors: dict[str, int] = {}

    def record_error(self, source: str, kind: str, status: str) -> None:
        key = f"{source}.{kind}.{status}"
        self.errors[key] = self.errors.get(key, 0) + 1

    def record(self, source: str, kind: str, cache_hit: bool) -> None:
        counts = self.cache_hits if cache_hit else self.network
        key = f"{source}.{kind}"
        counts[key] = counts.get(key, 0) + 1


class CachedApi:
    """GET JSON with a read-through cache. 404 is cached as None."""

    def __init__(
        self,
        name: str,
        http: httpx.AsyncClient,
        cache: Cache,
        cache_ttl_seconds: int,
        max_retries: int,
        usage: ApiUsage | None = None,
    ) -> None:
        self.name = name
        self._usage = usage or ApiUsage()
        self._http = http
        self._cache = cache
        self._ttl = cache_ttl_seconds
        self._max_retries = max_retries

    async def get_json(
        self,
        kind: str,
        path: str,
        params: dict[str, str],
        cache_key: str,
        limiter: RateLimiter,
        secret_params: dict[str, str] | None = None,
        json_404: bool = False,
    ) -> dict[str, Any] | None:
        """With `json_404`, a 404 returns its JSON body, and one without JSON is an error."""
        key = f"refcheck:{self.name}:{cache_key}"
        cached = await asyncio.to_thread(self._cache.get, key)
        self._usage.record(self.name, kind, cache_hit=cached is not None)
        if cached is not None:
            log.debug("resolver call", extra={"source": self.name, "kind": kind, "cache": "hit"})
            loaded: dict[str, Any] | None = json.loads(cached)
            return loaded

        all_params = {**params, **(secret_params or {})}
        for attempt in range(self._max_retries + 1):
            start = time.monotonic()
            try:
                async with limiter:
                    with span(f"{self.name}.{kind}", attempt=attempt) as current:
                        response = await self._http.get(path, params=all_params)
                        current.set_attribute("http.status_code", response.status_code)
            except httpx.TransportError as exc:
                status, retry_after = type(exc).__name__, None
            else:
                status = str(response.status_code)
                retry_after = response.headers.get("retry-after")
                if response.status_code in (200, 404):
                    self._log(kind, status, start)
                    body = None
                    if response.status_code == 200 or json_404:
                        body = self._json(response, kind, status)
                    await asyncio.to_thread(self._cache.set, key, json.dumps(body), self._ttl)
                    return body
                if response.status_code not in RETRY_STATUSES:
                    self._log(kind, status, start)
                    self._usage.record_error(self.name, kind, status)
                    raise ApiError(f"{self.name} {kind} returned {status}")
            self._log(kind, status, start)
            if attempt < self._max_retries:
                await asyncio.sleep(_backoff(attempt, retry_after))
        self._usage.record_error(self.name, kind, status)
        raise ApiError(f"{self.name} {kind} failed after {self._max_retries + 1} attempts")

    def _json(self, response: httpx.Response, kind: str, status: str) -> dict[str, Any]:
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            self._usage.record_error(self.name, kind, f"{status}_not_json")
            raise ApiError(f"{self.name} {kind} returned {status} without a JSON object")
        return body

    def _log(self, kind: str, status: str, start: float) -> None:
        log.info(
            "resolver call",
            extra={
                "source": self.name,
                "kind": kind,
                "status": status,
                "latency_ms": round((time.monotonic() - start) * 1000),
                "cache": "miss",
            },
        )


def _backoff(attempt: int, retry_after: str | None) -> float:
    if retry_after and retry_after.isdigit():
        return min(float(retry_after), 30.0)
    return min(2.0**attempt, 16.0) + random.uniform(0, 0.5)  # noqa: S311 (jitter, not crypto)
