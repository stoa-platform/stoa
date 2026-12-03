# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for the monitoring stats time range (CAB-2900)."""

from unittest.mock import MagicMock, create_autospec

import pytest
from fastapi.testclient import TestClient

from src.routers import monitoring
from src.services.monitoring_service import MonitoringService

STATS_URL = "/v1/monitoring/transactions/stats"


@pytest.fixture
def monitoring_service(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    service = create_autospec(MonitoringService, instance=True, spec_set=True)
    service.get_transaction_stats_from_spans.return_value = None
    service.get_transaction_stats.return_value = None
    monkeypatch.setattr(monitoring.settings, "OPENSEARCH_TRACES_ENABLED", True)
    monkeypatch.setattr(monitoring, "_get_monitoring_service", lambda: service)
    return service


def _assert_forwarded_time_range(service: MagicMock, expected_minutes: int) -> None:
    for stats_method in (service.get_transaction_stats_from_spans, service.get_transaction_stats):
        stats_method.assert_awaited_once()
        minutes = stats_method.await_args.kwargs["time_range_minutes"]
        assert type(minutes) is int
        assert minutes == expected_minutes


def test_regression_cab_2900_defaults_to_sixty_minutes(
    client_as_tenant_admin: TestClient, monitoring_service: MagicMock
) -> None:
    response = client_as_tenant_admin.get(STATS_URL)

    assert response.status_code == 200
    _assert_forwarded_time_range(monitoring_service, 60)


@pytest.mark.parametrize("time_range", [1, 10080])
def test_regression_cab_2900_forwards_inclusive_bounds(
    client_as_tenant_admin: TestClient, monitoring_service: MagicMock, time_range: int
) -> None:
    response = client_as_tenant_admin.get(STATS_URL, params={"time_range": time_range})

    assert response.status_code == 200
    _assert_forwarded_time_range(monitoring_service, time_range)


def test_regression_cab_2900_rejects_time_range_below_minimum(
    client_as_tenant_admin: TestClient, monitoring_service: MagicMock
) -> None:
    response = client_as_tenant_admin.get(STATS_URL, params={"time_range": 0})

    assert response.status_code == 422
    assert monitoring_service.mock_calls == []


def test_regression_cab_2900_rejects_time_range_above_maximum(
    client_as_tenant_admin: TestClient, monitoring_service: MagicMock
) -> None:
    response = client_as_tenant_admin.get(STATS_URL, params={"time_range": 10081})

    assert response.status_code == 422
    assert monitoring_service.mock_calls == []
