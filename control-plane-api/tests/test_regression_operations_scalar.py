"""Regression tests for non-finite operations metrics."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from src.routers.operations import _extract_scalar


def _prom_vector(value: str) -> dict:
    return {"resultType": "vector", "result": [{"value": [0, value]}]}


@pytest.mark.parametrize("value", ["-Inf", "+Inf", "NaN"])
def test_regression_operations_scalar_fallback(value: str) -> None:
    assert _extract_scalar(_prom_vector(value), default=7.5) == 7.5


def test_regression_operations_keeps_valid_metrics(client_as_cpi_admin: TestClient) -> None:
    samples = ["0.02", "0.150", "42.5", "0.9995", "-Inf"]
    with patch("src.routers.operations.prometheus_client") as prometheus:
        prometheus.is_enabled = True
        prometheus.query = AsyncMock(side_effect=[_prom_vector(value) for value in samples])
        response = client_as_cpi_admin.get("/v1/operations/metrics")

    assert response.status_code == 200
    assert response.json() == {
        "error_rate": 2.0,
        "p95_latency_ms": 150.0,
        "requests_per_minute": 42.5,
        "uptime": 99.95,
        "active_alerts": None,
    }
