from unittest.mock import AsyncMock

import pytest

from src.services.monitoring_service import MonitoringService


@pytest.mark.parametrize(
    ("percentiles", "expected_p95", "expected_p99"),
    [
        pytest.param({"95.0": None, "99.0": None}, 0, 0, id="both-null"),
        pytest.param({"95.0": 45.678, "99.0": None}, 45.68, 0, id="null-p99"),
        pytest.param({}, 0, 0, id="missing"),
        pytest.param({"95.0": 45.678, "99.0": 91.234}, 45.68, 91.23, id="numeric"),
    ],
)
async def test_regression_transaction_latency_percentiles(
    percentiles: dict[str, float | None], expected_p95: float, expected_p99: float
) -> None:
    client = AsyncMock()
    client.search.return_value = {
        "hits": {"total": {"value": 10}},
        "aggregations": {
            "success_count": {"doc_count": 7},
            "error_count": {"doc_count": 2},
            "timeout_count": {"doc_count": 1},
            "latency_stats": {"avg": 12.5},
            "latency_percentiles": {"values": percentiles},
            "by_api": {"buckets": []},
            "by_status_code": {"buckets": []},
        },
    }

    stats = await MonitoringService(client).get_transaction_stats(tenant_id="t1")

    assert stats is not None
    assert stats.total_requests == 10
    assert stats.success_count == 7
    assert stats.error_count == 2
    assert stats.timeout_count == 1
    assert stats.p95_latency_ms == expected_p95
    assert stats.p99_latency_ms == expected_p99
