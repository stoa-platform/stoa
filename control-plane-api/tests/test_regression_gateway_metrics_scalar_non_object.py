# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.gateway_metrics_service import GatewayMetricsService


def test_regression_gateway_metrics_scalar_non_object() -> None:
    extract = GatewayMetricsService._extract_prometheus_scalar

    assert extract({"result": [None]}) == (None, None, False)
    assert extract({"result": []}) == (None, None, True)
