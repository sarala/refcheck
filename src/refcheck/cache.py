"""Cache behind an interface, with an in-memory fallback so Redis is never required."""

import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Protocol

import redis

log = logging.getLogger(__name__)


class Cache(Protocol):
    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str, ttl_seconds: int) -> None: ...
    def ping(self) -> bool: ...


class MemoryCache:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self._data.get(key)

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._data[key] = value

    def ping(self) -> bool:
        return True


class RedisCache:
    """Redis errors count as misses, so an outage or a used-up quota slows checks but does not
    fail them."""

    def __init__(self, url: str) -> None:
        self._client = redis.Redis.from_url(url, decode_responses=True, socket_timeout=3)

    def get(self, key: str) -> str | None:
        try:
            value = self._client.get(key)
        except redis.RedisError as exc:
            log.warning("cache read failed", extra={"error": type(exc).__name__})
            return None
        return value if isinstance(value, str) else None

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        try:
            self._client.set(key, value, ex=ttl_seconds)
        except redis.RedisError as exc:
            log.warning("cache write failed", extra={"error": type(exc).__name__})

    def ping(self) -> bool:
        return bool(self._client.ping())


class SqliteCache:
    """File-backed cache for eval runs, persisted between CI runs with actions/cache.

    With `frozen=True` entries never expire, so before/after runs see identical
    API responses and differences come from the code alone.
    """

    def __init__(self, path: str, frozen: bool = False) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT, expires REAL)"
        )
        self._lock = threading.Lock()
        self._frozen = frozen

    def get(self, key: str) -> str | None:
        with self._lock:
            row = self._db.execute(
                "SELECT value, expires FROM cache WHERE key = ?", (key,)
            ).fetchone()
        if row is None or (not self._frozen and row[1] < time.time()):
            return None
        value: str = row[0]
        return value

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO cache VALUES (?, ?, ?)",
                (key, value, time.time() + ttl_seconds),
            )
            self._db.commit()

    def ping(self) -> bool:
        return True


def make_cache(url: str | None) -> Cache:
    return RedisCache(url) if url else MemoryCache()
