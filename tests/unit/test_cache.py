from refcheck.cache import MemoryCache, make_cache


def test_memory_cache_round_trip() -> None:
    cache = make_cache(None)
    assert isinstance(cache, MemoryCache)
    cache.set("k", "v", ttl_seconds=60)
    assert cache.get("k") == "v"
    assert cache.ping()
