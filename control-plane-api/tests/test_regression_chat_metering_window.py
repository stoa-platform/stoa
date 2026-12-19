"""Regression tests for calendar-day windows in chat token usage statistics."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.models.chat_token_usage import ChatTokenUsage
from src.repositories.chat_token_usage_repository import ChatTokenUsageRepository


async def _usage_stats_for_window(
    days: int, tokens_by_day_offset: dict[int, int], *, group_by_source: bool = False
) -> dict[str, Any]:
    now = datetime(2026, 1, 3, tzinfo=UTC)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(ChatTokenUsage.__table__.create)
        async with AsyncSession(engine) as session:
            for offset, tokens in tokens_by_day_offset.items():
                session.add(
                    ChatTokenUsage(
                        tenant_id="t1",
                        user_id="u1",
                        model="test",
                        period_date=now.date() + timedelta(days=offset),
                        input_tokens=tokens,
                        total_tokens=tokens,
                        request_count=1,
                    )
                )
            await session.flush()
            with patch("src.repositories.chat_token_usage_repository.datetime") as clock:
                clock.now.return_value = now
                return await ChatTokenUsageRepository(session).get_usage_stats(
                    "t1", days=days, group_by_source=group_by_source
                )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_regression_usage_window_one_day_excludes_yesterday() -> None:
    stats = await _usage_stats_for_window(1, {-1: 100, 0: 40})

    assert stats["total_tokens"] == stats["today_tokens"] == 40


@pytest.mark.asyncio
@pytest.mark.parametrize("group_by_source", [False, True])
async def test_regression_usage_window_seven_days_boundaries(group_by_source: bool) -> None:
    stats = await _usage_stats_for_window(7, {-7: 100, -6: 20, 0: 40, 1: 200}, group_by_source=group_by_source)

    assert stats["total_tokens"] == 60
    assert stats["today_tokens"] == 40
    assert stats["total_requests"] == 2
    assert stats["top_users"] == [{"user_id": "u1", "tokens": 60}]
    assert [row["tokens"] for row in stats["daily_breakdown"]] == [20, 40]
