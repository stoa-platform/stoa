# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.prometheus_client import PrometheusClient


def test_regression_extract_daily_stats_handles_infinity_and_nan() -> None:
    values = [[0, "+Inf"], [86_400, "-Inf"], [172_800, "NaN"], [259_200, "7"]]
    result = {"resultType": "matrix", "result": [{"values": values}]}

    assert PrometheusClient()._extract_daily_stats(result) == [
        {"date": "1970-01-01", "calls": 0},
        {"date": "1970-01-02", "calls": 0},
        {"date": "1970-01-03", "calls": 0},
        {"date": "1970-01-04", "calls": 7},
    ]
