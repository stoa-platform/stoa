# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Exercise quota usage repository operations against an in-memory database."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.models.quota_usage import QuotaUsage
from src.repositories import quota_usage
from src.repositories.quota_usage import QuotaUsageRepository

FROZEN_NOW = datetime(2026, 3, 10, 14, 23, 45, tzinfo=UTC)


@pytest.fixture
def frozen_today(monkeypatch: pytest.MonkeyPatch) -> date:
    clock = Mock(wraps=datetime)
    clock.now.return_value = FROZEN_NOW
    clock.utcnow.return_value = FROZEN_NOW.replace(tzinfo=None)
    monkeypatch.setattr(quota_usage, "datetime", clock)
    return FROZEN_NOW.date()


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


async def test_regression_cab_2830_increment_creates_todays_usage(
    quota_session: AsyncSession, frozen_today: date
) -> None:
    consumer_id = uuid4()

    await QuotaUsageRepository(quota_session).increment(consumer_id, "acme", bandwidth_bytes=128)

    usage = (await quota_session.scalars(select(QuotaUsage))).one()
    assert usage.consumer_id == consumer_id
    assert usage.tenant_id == "acme"
    assert usage.period_start_daily == frozen_today
    assert usage.period_start_monthly == frozen_today.replace(day=1)
    assert usage.request_count_daily == 1
    assert usage.request_count_monthly == 1
    assert usage.bandwidth_bytes_daily == 128
    assert usage.bandwidth_bytes_monthly == 128


async def test_regression_cab_2830_increment_accumulates_requests_and_bandwidth(
    quota_session: AsyncSession,
    frozen_today: date,
) -> None:
    repository = QuotaUsageRepository(quota_session)
    consumer_id = uuid4()

    await repository.increment(consumer_id, "acme", bandwidth_bytes=128)
    await repository.increment(consumer_id, "acme", bandwidth_bytes=256)

    usage = (await quota_session.scalars(select(QuotaUsage))).one()
    assert usage.request_count_daily == 2
    assert usage.request_count_monthly == 2
    assert usage.bandwidth_bytes_daily == 384
    assert usage.bandwidth_bytes_monthly == 384


async def test_regression_cab_2830_increment_preserves_existing_counts(
    quota_session: AsyncSession, frozen_today: date
) -> None:
    consumer_id = uuid4()
    usage_id = uuid4()
    quota_session.add(
        QuotaUsage(
            id=usage_id,
            consumer_id=consumer_id,
            tenant_id="acme",
            period_start_daily=frozen_today,
            period_start_monthly=frozen_today.replace(day=1),
            request_count_daily=3,
            request_count_monthly=17,
        )
    )
    await quota_session.commit()

    usage = await QuotaUsageRepository(quota_session).increment(consumer_id, "acme")

    assert usage.id == usage_id
    assert usage.request_count_daily == 4
    assert usage.request_count_monthly == 18


async def test_regression_cab_2830_get_current_does_not_create_usage(
    quota_session: AsyncSession, frozen_today: date
) -> None:
    consumer_id = uuid4()
    yesterday = frozen_today - timedelta(days=1)
    quota_session.add(
        QuotaUsage(
            consumer_id=consumer_id,
            tenant_id="acme",
            period_start_daily=yesterday,
            period_start_monthly=yesterday.replace(day=1),
        )
    )
    await quota_session.commit()

    assert await QuotaUsageRepository(quota_session).get_current(consumer_id, "acme") is None
    assert (await quota_session.scalars(select(QuotaUsage.period_start_daily))).all() == [yesterday]


async def test_regression_cab_2830_reset_requires_todays_usage(quota_session: AsyncSession, frozen_today: date) -> None:
    consumer_id = uuid4()
    yesterday = frozen_today - timedelta(days=1)
    quota_session.add(
        QuotaUsage(
            consumer_id=consumer_id,
            tenant_id="acme",
            period_start_daily=yesterday,
            period_start_monthly=yesterday.replace(day=1),
            request_count_daily=4,
        )
    )
    await quota_session.commit()

    assert await QuotaUsageRepository(quota_session).reset(consumer_id, "acme") is None

    usage = (await quota_session.scalars(select(QuotaUsage))).one()
    assert usage.period_start_daily == yesterday
    assert usage.request_count_daily == 4


async def test_regression_cab_2830_reset_clears_counters_and_records_time(
    quota_session: AsyncSession, frozen_today: date
) -> None:
    consumer_id = uuid4()
    quota_session.add(
        QuotaUsage(
            consumer_id=consumer_id,
            tenant_id="acme",
            period_start_daily=frozen_today,
            period_start_monthly=frozen_today.replace(day=1),
            request_count_daily=3,
            request_count_monthly=17,
            bandwidth_bytes_daily=300,
            bandwidth_bytes_monthly=1700,
        )
    )
    await quota_session.commit()

    usage = await QuotaUsageRepository(quota_session).reset(consumer_id, "acme")

    assert usage is not None
    assert usage.request_count_daily == 0
    assert usage.request_count_monthly == 0
    assert usage.bandwidth_bytes_daily == 0
    assert usage.bandwidth_bytes_monthly == 0
    assert usage.last_reset_at == FROZEN_NOW.replace(tzinfo=None)


async def test_regression_cab_2830_list_by_tenant_paginates_todays_usage_in_daily_order(
    quota_session: AsyncSession, frozen_today: date
) -> None:
    lowest, highest, middle = uuid4(), uuid4(), uuid4()
    rows = [
        (lowest, "acme", frozen_today, 2, 30),
        (highest, "acme", frozen_today, 9, 10),
        (middle, "acme", frozen_today, 5, 20),
        (highest, "acme", frozen_today - timedelta(days=1), 99, 99),
        (highest, "other-tenant", frozen_today, 100, 100),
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
    repository = QuotaUsageRepository(quota_session)

    first_page, first_total = await repository.list_by_tenant("acme", page=1, page_size=2)
    second_page, second_total = await repository.list_by_tenant("acme", page=2, page_size=2)

    assert [usage.consumer_id for usage in first_page] == [highest, middle]
    assert [usage.consumer_id for usage in second_page] == [lowest]
    assert first_total == second_total == 3


async def test_regression_quota_pagination_stable_on_equal_daily_counts(
    quota_session: AsyncSession, frozen_today: date
) -> None:
    consumer_ids = [UUID(f"aaaaaaaa-aaaa-4aaa-8aaa-{i:012d}") for i in (1, 2, 3)]
    quota_session.add_all(
        QuotaUsage(
            consumer_id=consumer_id,
            tenant_id="acme",
            period_start_daily=frozen_today,
            period_start_monthly=frozen_today.replace(day=1),
            request_count_daily=10,
        )
        for consumer_id in reversed(consumer_ids)
    )
    await quota_session.commit()
    repository = QuotaUsageRepository(quota_session)

    first_page, first_total = await repository.list_by_tenant("acme", page=1, page_size=2)
    second_page, second_total = await repository.list_by_tenant("acme", page=2, page_size=2)

    assert first_total == second_total == 3
    assert [usage.consumer_id for usage in first_page] == consumer_ids[:2]
    assert [usage.consumer_id for usage in second_page] == consumer_ids[2:]
    assert len({usage.consumer_id for usage in first_page + second_page}) == 3
