# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for tenant isolation in the quota plan cache."""

from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.dependencies import quota
from src.services.cache_service import TTLCache


def _plan_query_results(limits: dict[str, int]) -> tuple[Mock, Mock]:
    subscription_result = Mock()
    subscription_result.first.return_value = SimpleNamespace(plan_id=uuid4())
    plan_result = Mock()
    plan_result.scalar_one_or_none.return_value = SimpleNamespace(**limits)
    return subscription_result, plan_result


async def test_regression_cab_2841_quota_plan_cache_isolates_tenants(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quota, "quota_plan_cache", TTLCache(default_ttl_seconds=30))
    consumer_id = uuid4()
    tenant_a_limits = {"daily_request_limit": 500, "monthly_request_limit": 15000}
    tenant_b_limits = {"daily_request_limit": 1000, "monthly_request_limit": 30000}
    db = Mock(spec=AsyncSession)
    db.execute.side_effect = [*_plan_query_results(tenant_a_limits), *_plan_query_results(tenant_b_limits)]

    assert await quota._get_plan_limits(consumer_id, "tenant-a", db) == tenant_a_limits
    assert await quota._get_plan_limits(consumer_id, "tenant-b", db) == tenant_b_limits
    assert db.execute.await_count == 4

    db.execute.reset_mock()
    assert await quota._get_plan_limits(consumer_id, "tenant-a", db) == tenant_a_limits
    assert await quota._get_plan_limits(consumer_id, "tenant-b", db) == tenant_b_limits
    db.execute.assert_not_called()
