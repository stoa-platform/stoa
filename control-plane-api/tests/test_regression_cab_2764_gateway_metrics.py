# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for the per-gateway metrics response (CAB-2764)."""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models.gateway_deployment import DeploymentSyncStatus, GatewayDeployment
from src.models.gateway_instance import GatewayInstance, GatewayInstanceStatus, GatewayType


def test_regression_cab_2764_gateway_metrics_openapi_response(app: FastAPI) -> None:
    operation = app.openapi()["paths"]["/v1/admin/gateways/{gateway_id}/metrics"]["get"]
    assert operation["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/GatewayInstanceMetricsResponse"
    }


@pytest.mark.parametrize("last_health_check", ["2026-02-18T10:00:00+00:00", None], ids=["utc-offset", "null"])
def test_regression_cab_2764_gateway_metrics_payload(
    client_as_cpi_admin: TestClient, mock_db_session: AsyncMock, last_health_check: str | None
) -> None:
    gateway = GatewayInstance(
        id=uuid4(),
        name="kong-standalone",
        display_name="Kong DB-less",
        gateway_type=GatewayType.KONG,
        status=GatewayInstanceStatus.ONLINE,
        last_health_check=datetime.fromisoformat(last_health_check) if last_health_check else None,
    )
    last_attempt = "2026-02-18T09:00:00+00:00"
    deployment = GatewayDeployment(
        id=uuid4(),
        api_catalog_id=uuid4(),
        gateway_instance_id=gateway.id,
        sync_status=DeploymentSyncStatus.ERROR,
        sync_error="Connection timed out",
        sync_attempts=3,
        last_sync_attempt=datetime.fromisoformat(last_attempt),
    )
    sync_counts = {"pending": 1, "syncing": 2, "synced": 6, "drifted": 3, "error": 4, "deleting": 0}
    error_rows = MagicMock()
    error_rows.scalars.return_value.all.return_value = [deployment]
    mock_db_session.execute.side_effect = [
        MagicMock(scalar_one_or_none=MagicMock(return_value=gateway)),
        *(MagicMock(scalar_one=MagicMock(return_value=sync_counts[status.value])) for status in DeploymentSyncStatus),
        error_rows,
    ]

    response = client_as_cpi_admin.get(f"/v1/admin/gateways/{gateway.id}/metrics")

    assert response.status_code == 200
    assert response.json() == {
        "gateway_id": str(gateway.id),
        "name": "kong-standalone",
        "display_name": "Kong DB-less",
        "gateway_type": "kong",
        "status": "online",
        "last_health_check": last_health_check,
        "sync": {**sync_counts, "total_deployments": 16, "sync_percentage": 37.5},
        "recent_errors": [
            {
                "deployment_id": str(deployment.id),
                "api_catalog_id": str(deployment.api_catalog_id),
                "error": "Connection timed out",
                "attempts": 3,
                "last_attempt": last_attempt,
            }
        ],
    }
