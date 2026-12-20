# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.prometheus_client import PrometheusClient


def test_regression_provider_cost_finite() -> None:
    result = {"result": [{"value": [0, value]} for value in ("NaN", "+Inf", "-Inf", "12.75")]}

    entries = PrometheusClient()._extract_provider_breakdown(result)

    assert [entry["cost_usd"] for entry in entries] == [12.75, 0.0, 0.0, 0.0]
