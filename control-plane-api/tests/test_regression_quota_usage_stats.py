"""Exercise monthly quota usage and statistics against an in-memory database."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.models.quota_usage import QuotaUsage
from src.repositories import quota_usage
from src.repositories.quota_usage import QuotaUsageRepository


@pytest.fixture
def frozen_today(monkeypatch: pytest.MonkeyPatch) -> date:
    now = datetime(2026, 3, 10, tzinfo=UTC)
    clock = Mock(wraps=datetime)
    clock.now.return_value = now
    clock.utcnow.return_value = now.replace(tzinfo=None)
    monkeypatch.setattr(quota_usage, "datetime", clock)
    return now.date()


@pytest.fixture
async def quota_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(QuotaUsage.__table__.create)
        async with AsyncSession(engine) as session:
            yield session
    finally:
        await engine.dispose()


@pytest.mark.parametrize("earlier_monthly_count", [10, 40], ids=["carry-over", "reset"])
async def test_regression_quota_stats_use_latest_current_month_row(
    quota_session: AsyncSession, frozen_today: date, earlier_monthly_count: int
) -> None:
    active, inactive, previous_month = uuid4(), uuid4(), uuid4()
    rows = [
        (active, "acme", date(2026, 3, 8), 3, earlier_monthly_count),
        (active, "acme", frozen_today, 5, 15),
        (inactive, "acme", date(2026, 3, 9), 8, 30),
        (previous_month, "acme", date(2026, 2, 28), 70, 100),
        (active, "other-tenant", frozen_today, 90, 200),
    ]

    quota_session.add_all(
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
    await quota_session.commit()
    stats = await QuotaUsageRepository(quota_session).get_stats("acme")

    assert stats == {
        "total_requests_today": 5,
        "total_requests_month": 45,
        "top_consumers": [
            {"consumer_id": inactive, "request_count_monthly": 30},
            {"consumer_id": active, "request_count_monthly": 15},
        ],
        "near_limit": [],
    }


async def test_regression_cab_2846_monthly_total_includes_consumers_outside_top_ten(
    quota_session: AsyncSession, frozen_today: date
) -> None:
    tenant_id = "test-tenant"
    consumers_by_count = {count: uuid4() for count in range(1, 12)}
    quota_session.add_all(
        QuotaUsage(
            consumer_id=consumer_id,
            tenant_id=tenant_id,
            period_start_daily=frozen_today,
            period_start_monthly=frozen_today.replace(day=1),
            request_count_monthly=monthly_count,
        )
        for monthly_count, consumer_id in consumers_by_count.items()
    )
    await quota_session.commit()

    stats = await QuotaUsageRepository(quota_session).get_stats(tenant_id)

    assert stats["total_requests_month"] == 66
    assert stats["top_consumers"] == [
        {"consumer_id": consumers_by_count[count], "request_count_monthly": count} for count in range(11, 1, -1)
    ]


async def test_regression_cab_2825_get_or_create_rolls_over_existing_daily_row(
    quota_session: AsyncSession, frozen_today: date
) -> None:
    consumer_id, usage_id = uuid4(), uuid4()
    tenant_id = "test-tenant"
    quota_session.add(
        QuotaUsage(
            id=usage_id,
            consumer_id=consumer_id,
            tenant_id=tenant_id,
            period_start_daily=frozen_today,
            period_start_monthly=date(2026, 2, 1),
            request_count_daily=3,
            bandwidth_bytes_daily=300,
            request_count_monthly=17,
            bandwidth_bytes_monthly=1700,
        )
    )
    await quota_session.commit()

    usage = await QuotaUsageRepository(quota_session).get_or_create(consumer_id, tenant_id)

    assert usage.id == usage_id
    assert usage.period_start_daily == frozen_today
    assert usage.period_start_monthly == date(2026, 3, 1)
    assert usage.request_count_monthly == 0
    assert usage.bandwidth_bytes_monthly == 0
    assert usage.request_count_daily == 3
    assert usage.bandwidth_bytes_daily == 300


@pytest.mark.parametrize(
    ("latest_day", "expected_monthly_requests", "expected_monthly_bandwidth"),
    [
        pytest.param(date(2026, 3, 9), 17, 1700, id="carry-over-current-month"),
        pytest.param(date(2026, 2, 28), 0, 0, id="reset-previous-month"),
    ],
)
async def test_regression_cab_2825_get_or_create_initializes_new_daily_row(
    quota_session: AsyncSession,
    frozen_today: date,
    latest_day: date,
    expected_monthly_requests: int,
    expected_monthly_bandwidth: int,
) -> None:
    consumer_id = uuid4()
    tenant_id = "test-tenant"
    latest_usage_id = uuid4()
    earlier_day = latest_day - timedelta(days=1)
    quota_session.add_all(
        [
            QuotaUsage(
                consumer_id=consumer_id,
                tenant_id=tenant_id,
                period_start_daily=earlier_day,
                period_start_monthly=earlier_day.replace(day=1),
                request_count_monthly=29,
                bandwidth_bytes_monthly=2900,
            ),
            QuotaUsage(
                id=latest_usage_id,
                consumer_id=consumer_id,
                tenant_id=tenant_id,
                period_start_daily=latest_day,
                period_start_monthly=latest_day.replace(day=1),
                request_count_daily=3,
                bandwidth_bytes_daily=300,
                request_count_monthly=17,
                bandwidth_bytes_monthly=1700,
            ),
        ]
    )
    await quota_session.commit()

    usage = await QuotaUsageRepository(quota_session).get_or_create(consumer_id, tenant_id)

    assert usage.id != latest_usage_id
    assert usage.period_start_daily == frozen_today
    assert usage.period_start_monthly == date(2026, 3, 1)
    assert usage.request_count_monthly == expected_monthly_requests
    assert usage.bandwidth_bytes_monthly == expected_monthly_bandwidth
    assert usage.request_count_daily == 0
    assert usage.bandwidth_bytes_daily == 0
