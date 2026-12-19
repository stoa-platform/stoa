# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.gateway_metrics_service import GatewayMetricsService


def test_regression_gateway_metrics_overflow() -> None:
    for sample in ([0, 10**400], [1e30, "1"]):
        result = {"result": [{"value": sample}]}
        assert GatewayMetricsService._extract_prometheus_scalar(result) == (None, None, False)
        assert GatewayMetricsService._extract_prometheus_vector(result) == ([], False)

    encoded_timestamp = {"result": [{"value": [0, "1e30"]}]}
    assert GatewayMetricsService._extract_prometheus_timestamp(encoded_timestamp) == (None, False)
