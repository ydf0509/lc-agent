import pytest

from kvcache import TTLCache


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make(max_size=3, ttl=10.0):
    clock = FakeClock()
    return TTLCache(max_size=max_size, ttl=ttl, clock=clock), clock


def test_set_get():
    cache, _ = make()
    cache.set("a", 1)
    assert cache.get("a") == 1
    assert cache.get("missing") is None
    assert cache.get("missing", 42) == 42


def test_expiry():
    cache, clock = make(ttl=10)
    cache.set("a", 1)
    clock.now = 9.9
    assert cache.get("a") == 1
    clock.now = 10.0
    assert cache.get("a") is None
    assert "a" not in cache


def test_get_does_not_extend_ttl():
    cache, clock = make(ttl=10)
    cache.set("a", 1)
    clock.now = 8
    cache.get("a")
    clock.now = 11
    assert cache.get("a") is None


def test_set_existing_refreshes_ttl():
    cache, clock = make(ttl=10)
    cache.set("a", 1)
    clock.now = 8
    cache.set("a", 2)
    clock.now = 15
    assert cache.get("a") == 2


def test_lru_eviction():
    cache, _ = make(max_size=2)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.set("c", 3)
    assert "a" not in cache
    assert cache.get("b") == 2 and cache.get("c") == 3


def test_get_refreshes_recency():
    cache, _ = make(max_size=2)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.get("a")
    cache.set("c", 3)
    assert "a" in cache
    assert "b" not in cache


def test_expired_entries_freed_before_eviction():
    cache, clock = make(max_size=2, ttl=10)
    cache.set("old", 1)
    clock.now = 5
    cache.set("b", 2)
    clock.now = 11
    cache.set("c", 3)
    assert "b" in cache and "c" in cache
    assert len(cache) == 2


def test_len_counts_only_live():
    cache, clock = make(ttl=10)
    cache.set("a", 1)
    clock.now = 5
    cache.set("b", 2)
    assert len(cache) == 2
    clock.now = 12
    assert len(cache) == 1


def test_contains_does_not_refresh_recency():
    cache, _ = make(max_size=2)
    cache.set("a", 1)
    cache.set("b", 2)
    assert "a" in cache
    cache.set("c", 3)
    assert "a" not in cache


def test_invalid_args():
    with pytest.raises(ValueError):
        TTLCache(max_size=0, ttl=1)
    with pytest.raises(ValueError):
        TTLCache(max_size=1, ttl=0)


def test_none_value_is_cached():
    cache, _ = make()
    cache.set("a", None)
    assert "a" in cache
    assert cache.get("a", "default") is None
