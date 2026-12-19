import asyncio

from src.services.cache_service import TTLCache


def test_regression_cache_expired_write() -> None:
    async def check_expired_writes() -> None:
        cache = TTLCache(max_size=1)
        await cache.set("a", 1)

        await cache.set("b", 2, 0)
        assert await cache.get("a") == 1

        await cache.set("a", 1, -1)
        assert cache.stats()["size"] == 0

    asyncio.run(check_expired_writes())
