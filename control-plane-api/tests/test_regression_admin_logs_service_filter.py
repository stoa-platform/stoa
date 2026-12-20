# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi.testclient import TestClient

from src.services.admin_logs_service import AdminLogsService


@pytest.mark.parametrize(
    ("service", "selector"),
    [
        ("all", '=~"stoa-gateway|control-plane-api|keycloak"'),
        ("gateway", '="stoa-gateway"'),
        ("api", '="control-plane-api"'),
        ("auth", '="keycloak"'),
    ],
)
def test_regression_admin_logs_service_filter(client_as_tenant_admin: TestClient, service: str, selector: str) -> None:
    with patch("src.routers.admin_logs.loki_client.query_range", return_value=[]) as query:
        response = client_as_tenant_admin.get("/v1/admin/logs", params={"service": service})

    assert response.status_code == 200
    logql = query.call_args.kwargs["logql"]
    assert selector in logql
    assert '| tenant_id="acme"' in logql


@pytest.mark.parametrize("service", ["unknown", ""])
def test_regression_admin_logs_router_rejects_service(client_as_cpi_admin: TestClient, service: str) -> None:
    with (
        patch.object(AdminLogsService, "query_logs", autospec=True, side_effect=AdminLogsService.query_logs) as logs,
        patch("src.routers.admin_logs.loki_client.query_range", return_value=[]) as query,
    ):
        response = client_as_cpi_admin.get("/v1/admin/logs", params={"service": service})

    assert response.status_code == 400
    logs.assert_not_called()
    query.assert_not_called()


@pytest.mark.parametrize("service", ["unknown", ""])
async def test_regression_admin_logs_rejects_invalid_filter(service: str) -> None:
    loki = AsyncMock()
    loki.query_range.return_value = []
    svc = AdminLogsService(loki, Mock())
    with pytest.raises(ValueError, match="Invalid service"):
        await svc.query_logs(service=service)
    loki.query_range.assert_not_called()
