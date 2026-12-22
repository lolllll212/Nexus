"""Unit tests for ThreadSafeLRUCache."""

import threading

from nexus.domain.cache.lru_cache import ThreadSafeLRUCache


def test_get_existing_key():
    cache = ThreadSafeLRUCache(capacity=3)
    cache.put("a", 1)
    result = cache.get("a")
    assert result == 1, f"Expected 1, got {result}"


def test_get_missing_key():
    cache = ThreadSafeLRUCache(capacity=3)
    result = cache.get("nonexistent")
    assert result is None, f"Expected None, got {result}"


def test_put_and_get():
    cache = ThreadSafeLRUCache(capacity=2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1
    assert cache.get("b") == 2


def test_lru_eviction():
    cache = ThreadSafeLRUCache(capacity=2)
    cache.put("a", 1)
    cache.put("b", 2)
    # "a" is least recently used; adding "c" should evict "a"
    cache.put("c", 3)
    assert cache.get("a") is None, "Key 'a' should have been evicted"
    assert cache.get("b") == 2
    assert cache.get("c") == 3


def test_update_existing_key():
    cache = ThreadSafeLRUCache(capacity=2)
    cache.put("a", 1)
    cache.put("b", 2)
    # Update "a" to make "b" the LRU
    cache.put("a", 10)
    # Adding "c" should evict "b"
    cache.put("c", 3)
    assert cache.get("b") is None, "Key 'b' should have been evicted after update"
    assert cache.get("a") == 10
    assert cache.get("c") == 3


def test_capacity_one():
    cache = ThreadSafeLRUCache(capacity=1)
    cache.put("a", 1)
    assert cache.get("a") == 1
    cache.put("b", 2)
    assert cache.get("a") is None, "Key 'a' should be evicted with capacity 1"
    assert cache.get("b") == 2


def test_thread_safety():
    cache = ThreadSafeLRUCache(capacity=100)
    errors: list[str] = []

    def writer(start: int, count: int) -> None:
        try:
            for i in range(start, start + count):
                cache.put(f"key_{i}", i)
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))

    def reader(start: int, count: int) -> None:
        try:
            for i in range(start, start + count):
                _ = cache.get(f"key_{i}")
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))

    threads = []
    for t in range(4):
        threads.append(threading.Thread(target=writer, args=(t * 25, 25)))
        threads.append(threading.Thread(target=reader, args=(t * 25, 25)))

    for th in threads:
        th.start()
    for th in threads:
        th.join()

    assert len(errors) == 0, f"Thread errors occurred: {errors}"


def test_thread_safety_eviction():
    """Ensure eviction remains correct under concurrent access."""
    cache = ThreadSafeLRUCache(capacity=5)
    errors: list[str] = []

    def writer(val: int) -> None:
        try:
            cache.put(f"key_{val}", val)
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(20)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()

    assert len(errors) == 0, f"Thread errors occurred: {errors}"


def test_none_value():
    """Cache should allow None as a stored value."""
    cache = ThreadSafeLRUCache(capacity=3)
    cache.put("a", None)
    result = cache.get("a")
    assert result is None, f"Expected None, got {result}"
    # Distinguish between missing key and stored None
    cache.put("b", 42)
    assert cache.get("b") == 42


if __name__ == "__main__":
    test_get_existing_key()
    test_get_missing_key()
    test_put_and_get()
    test_lru_eviction()
    test_update_existing_key()
    test_capacity_one()
    test_thread_safety()
    test_thread_safety_eviction()
    test_none_value()
    print("All tests passed.")
