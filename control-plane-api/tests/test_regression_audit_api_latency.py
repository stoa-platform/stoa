# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
from unittest.mock import AsyncMock

from src.services.monitoring_service import MonitoringService


async def test_regression_audit_api_weighted_latency() -> None:
    def bucket(path: str, requests: int, count: int, total_ms: int) -> dict:
        return {
            "key": path,
            "doc_count": requests,
            "errors": {"doc_count": 1},
            "latency_stats": {"count": count, "sum": total_ms},
        }

    buckets = [bucket("/v1/apis/a", 91, 90, 900), bucket("/v1/apis/b", 10, 10, 1000), bucket("/v1/users", 1, 0, 0)]
    client = AsyncMock()
    for paths in (buckets, buckets[::-1]):
        client.search.return_value = {
            "hits": {"total": {"value": 102}},
            "aggregations": {
                "success_count": {"doc_count": 99},
                "error_count": {"doc_count": 3},
                "timeout_count": {"doc_count": 0},
                "latency_stats": {"avg": 19},
                "latency_percentiles": {"values": {}},
                "by_status_code": {"buckets": []},
                "by_api": {"buckets": paths},
            },
        }
        result = await MonitoringService(client).get_transaction_stats(tenant_id=None)
        assert result is not None
        assert result.by_api["apis"] == {"total": 101, "success": 99, "errors": 2, "avg_latency_ms": 19.0}
        assert result.by_api["users"]["avg_latency_ms"] == 0
        aggs = client.search.call_args.kwargs["body"]["aggs"]["by_api"]["aggs"]
        assert aggs["latency_stats"] == {"stats": {"field": "response.latency_ms"}}
