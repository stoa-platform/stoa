# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.prometheus_client import PrometheusClient


def test_regression_extract_tool_stats_non_finite_values() -> None:
    result = {
        "result": [
            {"metric": {"tool_name": "search"}, "value": [0, "+Inf"]},
            {"metric": {"tool_name": "list"}, "value": [0, "-Inf"]},
            {"metric": {"tool_name": "read"}, "value": [0, "NaN"]},
            {"metric": {"tool_name": "write"}, "value": [0, "7"]},
        ]
    }

    tools = PrometheusClient()._extract_tool_stats(result)

    assert [tool["call_count"] for tool in tools] == [0, 0, 0, 7]
    assert [tool["tool_name"] for tool in tools] == ["search", "list", "read", "write"]
