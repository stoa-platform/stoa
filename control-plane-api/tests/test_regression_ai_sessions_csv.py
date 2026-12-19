# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import csv
from io import StringIO
from unittest.mock import AsyncMock

from src.models.traces_db import PipelineTraceDB, TraceStatusDB
from src.services.trace_service import TraceService


async def _export_duration(mock_db_session: AsyncMock, duration_ms: int | None) -> str:
    trace = PipelineTraceDB(
        trigger_type="ai-session",
        trigger_source="worker",
        status=TraceStatusDB.SUCCESS,
        total_duration_ms=duration_ms,
        steps=[],
    )
    mock_db_session.execute.return_value.scalars.return_value.all.return_value = [trace]

    output = await TraceService(mock_db_session).export_ai_sessions_csv()
    (row,) = csv.DictReader(StringIO(output))
    return row["duration_ms"]


async def test_regression_ai_sessions_csv_preserves_zero_duration(mock_db_session: AsyncMock) -> None:
    assert await _export_duration(mock_db_session, 0) == "0"


async def test_regression_ai_sessions_csv_keeps_missing_duration_empty(mock_db_session: AsyncMock) -> None:
    assert await _export_duration(mock_db_session, None) == ""


async def test_regression_ai_sessions_csv_preserves_positive_duration(mock_db_session: AsyncMock) -> None:
    assert await _export_duration(mock_db_session, 123) == "123"
