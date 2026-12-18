# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.execution_log import ErrorCategory, ExecutionLog
from src.services.diagnostic_service import DiagnosticService


def _service_with_logs(*logs: ExecutionLog) -> DiagnosticService:
    session = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    result.scalars.return_value.all.return_value = logs
    session.execute.return_value = result
    return DiagnosticService(session)


async def test_regression_diagnostic_zero_average() -> None:
    service = _service_with_logs(*(ExecutionLog(duration_ms=ms) for ms in (0, 40, None)))

    report = await service.diagnose("tenant", "gateway")

    assert report.timing.total_ms == 20.0


@pytest.mark.parametrize(("duration_ms", "expected"), [(0, 0.0), (None, None)])
async def test_regression_diagnostic_zero_only(duration_ms: int | None, expected: float | None) -> None:
    service = _service_with_logs(ExecutionLog(duration_ms=duration_ms))

    report = await service.diagnose("tenant", "gateway")

    assert report.timing.total_ms == expected


async def test_regression_diagnostic_history_zero() -> None:
    service = _service_with_logs(ExecutionLog(duration_ms=0))

    history = await service.get_history("tenant", "gateway")

    assert history.items[0].timing.total_ms == 0.0


@pytest.mark.parametrize(("category", "status_code"), [(ErrorCategory.TIMEOUT, 408), (None, 504)])
async def test_regression_diagnostic_timeout_zero(category: ErrorCategory | None, status_code: int) -> None:
    service = _service_with_logs(ExecutionLog(error_category=category, status_code=status_code, duration_ms=0))

    report = await service.diagnose("tenant", "gateway")

    cause = report.root_causes[0]
    assert "duration: 0ms" in cause.summary
    assert "duration: 0ms" in cause.evidence[0]
