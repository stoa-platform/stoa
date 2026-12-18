"""Regression tests for zero and missing prospect timing averages."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.schemas.prospects import ProspectsMetricsResponse
from src.services.prospects_service import get_metrics


async def _metrics_with_timing(db: AsyncMock, timing_row: SimpleNamespace | None) -> ProspectsMetricsResponse:
    result = db.execute.return_value
    result.first.side_effect = [
        SimpleNamespace(total=1, pending=0, opened=1, converted=0, expired=0),
        SimpleNamespace(total_feedback=0, promoters=0, passives=0, detractors=0, avg_score=None),
        timing_row,
    ]
    result.all.return_value = []
    return await get_metrics(db)


async def test_regression_prospects_zero_timing(mock_db_session: AsyncMock) -> None:
    row = SimpleNamespace(avg_time_to_tool=Decimal("0"), avg_time_to_open=Decimal("0"))
    metrics = await _metrics_with_timing(mock_db_session, row)

    assert metrics.avg_time_to_tool == 0.0
    assert metrics.timing.avg_time_to_first_tool_seconds == 0.0
    assert metrics.timing.avg_time_to_open_seconds == 0.0


@pytest.mark.parametrize("row", [None, SimpleNamespace(avg_time_to_tool=None, avg_time_to_open=None)])
async def test_regression_prospects_missing_timing(mock_db_session: AsyncMock, row: SimpleNamespace | None) -> None:
    metrics = await _metrics_with_timing(mock_db_session, row)

    assert metrics.avg_time_to_tool is None
    assert metrics.timing.avg_time_to_first_tool_seconds is None
    assert metrics.timing.avg_time_to_open_seconds is None


async def test_regression_prospects_mixed_timing(mock_db_session: AsyncMock) -> None:
    row = SimpleNamespace(avg_time_to_tool=Decimal("0"), avg_time_to_open=Decimal("12.5"))
    metrics = await _metrics_with_timing(mock_db_session, row)

    assert metrics.avg_time_to_tool == 0.0
    assert metrics.timing.avg_time_to_first_tool_seconds == 0.0
    assert metrics.timing.avg_time_to_open_seconds == 12.5
