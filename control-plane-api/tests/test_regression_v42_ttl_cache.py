import pytest

from src.services.cache_service import TTLCache


@pytest.mark.parametrize("capacity", [0, 1, 5])
async def test_regression_v42_small_cache_capacity(capacity: int) -> None:
    cache = TTLCache(max_size=capacity)
    for i in range(12):
        await cache.set(str(i), i)
        assert cache.stats()["size"] == min(i + 1, capacity)
        assert await cache.get(str(i)) == (i if capacity else None)


async def test_regression_v42_overwrite_preserves_entries() -> None:
    cache = TTLCache(max_size=10)
    for i in range(10):
        await cache.set(str(i), i)

    await cache.set("9", "updated")

    assert await cache.get("9") == "updated"
    for i in range(9):
        assert await cache.get(str(i)) == i
