"""Exercise monthly quota statistics against an in-memory database."""

from datetime import UTC, date, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.models.quota_usage import QuotaUsage
from src.repositories import quota_usage
from src.repositories.quota_usage import QuotaUsageRepository


@pytest.mark.parametrize("earlier_monthly_count", [10, 40], ids=["carry-over", "reset"])
async def test_regression_quota_stats_use_latest_current_month_row(
    monkeypatch: pytest.MonkeyPatch, earlier_monthly_count: int
) -> None:
    now = datetime(2026, 3, 10, tzinfo=UTC)
    clock = Mock(wraps=datetime)
    clock.now.return_value = now
    monkeypatch.setattr(quota_usage, "datetime", clock)
    today = now.date()

    active, inactive, previous_month = uuid4(), uuid4(), uuid4()
    rows = [
        (active, "acme", date(2026, 3, 8), 3, earlier_monthly_count),
        (active, "acme", today, 5, 15),
        (inactive, "acme", date(2026, 3, 9), 8, 30),
        (previous_month, "acme", date(2026, 2, 28), 70, 100),
        (active, "other-tenant", today, 90, 200),
    ]

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(QuotaUsage.__table__.create)
        async with AsyncSession(engine) as session:
            session.add_all(
                QuotaUsage(
                    consumer_id=consumer_id,
                    tenant_id=tenant_id,
                    period_start_daily=day,
                    period_start_monthly=day.replace(day=1),
                    request_count_daily=daily_count,
                    request_count_monthly=monthly_count,
                )
                for consumer_id, tenant_id, day, daily_count, monthly_count in rows
            )
            await session.commit()
            stats = await QuotaUsageRepository(session).get_stats("acme")
    finally:
        await engine.dispose()

    assert stats == {
        "total_requests_today": 5,
        "total_requests_month": 45,
        "top_consumers": [
            {"consumer_id": inactive, "request_count_monthly": 30},
            {"consumer_id": active, "request_count_monthly": 15},
        ],
        "near_limit": [],
    }
