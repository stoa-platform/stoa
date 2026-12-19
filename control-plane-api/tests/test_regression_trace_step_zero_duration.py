# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from sqlalchemy.ext.asyncio import AsyncSession

from src.models.traces_db import PipelineTraceDB
from src.services.trace_service import TraceService


async def test_regression_trace_step_preserves_zero_duration() -> None:
    trace = PipelineTraceDB(steps=[{"name": "fetch", "duration_ms": 42}])
    async with AsyncSession() as session:
        service = TraceService(session)

        await service.update_step(trace, "fetch", "done", duration_ms=None)
        assert trace.steps[0]["duration_ms"] == 42

        await service.update_step(trace, "fetch", "done", duration_ms=0)
        assert trace.steps[0]["duration_ms"] == 0
