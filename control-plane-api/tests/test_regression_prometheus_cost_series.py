# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import json

import pytest

from src.services.prometheus_client import PrometheusClient


@pytest.mark.parametrize("value", ["+Inf", "-Inf", "NaN"])
def test_regression_prometheus_cost_series_stays_json_safe(value: str) -> None:
    result = {"resultType": "matrix", "result": [{"values": [[0, value], [60, "1.25"]]}]}

    points = PrometheusClient()._extract_timeseries(result)

    assert points == [
        {"timestamp": "1970-01-01T00:00:00Z", "value": 0.0},
        {"timestamp": "1970-01-01T00:01:00Z", "value": 1.25},
    ]
    json.dumps(points, allow_nan=False)
