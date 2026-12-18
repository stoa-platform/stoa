# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for average durations in the execution error taxonomy."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

from src.models.execution_log import ErrorCategory
from src.repositories.execution_log import ExecutionLogRepository


async def _taxonomy_average(session: AsyncMock, average: Decimal | float | None) -> Decimal | float | None:
    result = session.execute.return_value
    result.scalar_one.return_value = 1
    result.all.return_value = [SimpleNamespace(error_category=ErrorCategory.BACKEND, count=1, avg_duration_ms=average)]

    items, _, _ = await ExecutionLogRepository(session).get_taxonomy(tenant_id="test-tenant")
    return items[0]["avg_duration_ms"]


async def test_regression_taxonomy_zero_average(mock_db_session: AsyncMock) -> None:
    assert await _taxonomy_average(mock_db_session, Decimal("0")) == 0


async def test_regression_taxonomy_null_average(mock_db_session: AsyncMock) -> None:
    assert await _taxonomy_average(mock_db_session, None) is None


async def test_regression_taxonomy_positive_average(mock_db_session: AsyncMock) -> None:
    assert await _taxonomy_average(mock_db_session, 12.34) == 12.3
