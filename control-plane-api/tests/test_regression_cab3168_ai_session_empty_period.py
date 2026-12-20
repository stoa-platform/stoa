# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from unittest.mock import AsyncMock, MagicMock

from src.services.trace_service import TraceService


async def test_regression_cab3168_empty_period_preserves_previous_deltas() -> None:
    trace = MagicMock(steps=[{"name": "session-summary", "details": {"cost_usd": 100, "total_tokens": 1000}}])
    current = MagicMock()
    current.scalars.return_value.all.return_value = []
    previous = MagicMock()
    previous.scalars.return_value.all.side_effect = [[trace], []]
    session = AsyncMock()
    session.execute.side_effect = [current, previous, current, previous]
    service = TraceService(session)

    stats = await service.get_ai_session_stats(days=7, tenant_id="acme", worker="worker-1")
    totals = stats["totals"]
    assert totals["sessions"] == totals["total_cost_usd"] == totals["total_tokens"] == 0
    assert totals["prev_cost_usd"] == 100
    assert totals["cost_delta_usd"] == -100
    assert totals["cost_delta_pct"] == -100
    assert totals["tokens_delta"] == -1000
    assert stats["by_model"] == stats["workers"] == stats["daily"] == []

    previous_query = session.execute.await_args.args[0]
    where = str(previous_query.whereclause.compile(compile_kwargs={"literal_binds": True}))
    assert "pipeline_traces.trigger_type = 'ai-session'" in where
    assert "pipeline_traces.tenant_id = 'acme'" in where
    assert "pipeline_traces.trigger_source = 'worker-1'" in where
    assert "pipeline_traces.created_at >=" in where
    assert "pipeline_traces.created_at <" in where

    empty = await service.get_ai_session_stats(days=7, tenant_id="acme", worker="worker-1")
    for field in ("prev_cost_usd", "cost_delta_usd", "cost_delta_pct", "tokens_delta"):
        assert empty["totals"][field] == 0
