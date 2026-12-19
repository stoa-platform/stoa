# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from unittest.mock import AsyncMock

from src.services.monitoring_service import MonitoringService


async def test_regression_monitoring_errors_above_504() -> None:
    client = AsyncMock()
    client.search.return_value = {
        "hits": {"hits": [], "total": {"value": 0}},
        "aggregations": {
            "success_count": {"doc_count": 0},
            "error_count": {"doc_count": 0},
            "timeout_count": {"doc_count": 0},
            "latency_stats": {"avg": None},
            "latency_percentiles": {"values": {}},
            "by_api": {"buckets": []},
            "by_status_code": {"buckets": []},
        },
    }
    service = MonitoringService(client)
    expected = {
        "bool": {
            "filter": [{"range": {"response.status_code": {"gte": 400}}}],
            "must_not": [{"term": {"response.status_code": 504}}],
        }
    }

    assert await service.list_transactions(tenant_id=None, status="error") == []
    assert await service.get_transaction_stats(tenant_id=None) is not None
    listing, stats = client.search.await_args_list
    assert expected in listing.kwargs["body"]["query"]["bool"]["filter"]
    assert stats.kwargs["body"]["aggs"]["error_count"]["filter"] == expected
