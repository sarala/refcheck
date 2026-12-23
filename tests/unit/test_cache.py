from refcheck.cache import MemoryCache, make_cache


def test_memory_cache_round_trip() -> None:
    cache = make_cache(None)
    assert isinstance(cache, MemoryCache)
    cache.set("k", "v", ttl_seconds=60)
    assert cache.get("k") == "v"
    assert cache.ping()


def test_sqlite_cache_persists_and_expires(tmp_path: object) -> None:
    from pathlib import Path

    from refcheck.cache import SqliteCache

    path = str(Path(str(tmp_path)) / "c.sqlite")
    SqliteCache(path).set("k", "v", ttl_seconds=60)
    SqliteCache(path).set("old", "x", ttl_seconds=-1)
    assert SqliteCache(path).get("k") == "v"
    assert SqliteCache(path).get("old") is None
    assert SqliteCache(path, frozen=True).get("old") == "x"


def test_redis_errors_count_as_misses() -> None:
    from refcheck.cache import RedisCache

    cache = RedisCache("redis://127.0.0.1:1/0")
    cache.set("k", "v", ttl_seconds=1)
    assert cache.get("k") is None
