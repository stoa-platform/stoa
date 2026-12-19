# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from src.auth.dependencies import User

EVENTS = "/v1/admin/gateways/metrics/guardrails/events"
GET_CLIENT = "src.opensearch.opensearch_integration.get_opensearch_client"


@pytest.mark.parametrize(
    ("parameter", "value"),
    [("limit", 0), ("limit", 101), ("time_range_minutes", 0), ("time_range_minutes", 10081)],
)
def test_regression_cab_2767_invalid_query(client_as_cpi_admin: TestClient, parameter: str, value: int) -> None:
    with patch(GET_CLIENT, return_value=None) as get_client:
        response = client_as_cpi_admin.get(EVENTS, params={parameter: value})

    assert response.status_code == 422
    get_client.assert_not_awaited()


@pytest.mark.parametrize("tenant_id", [None, ""])
def test_regression_cab_2767_missing_tenant(
    client_as_tenant_admin: TestClient, mock_user_tenant_admin: User, tenant_id: str | None
) -> None:
    mock_user_tenant_admin.tenant_id = tenant_id
    with patch(GET_CLIENT, return_value=None) as get_client:
        response = client_as_tenant_admin.get(EVENTS)

    assert response.status_code == 403
    get_client.assert_not_awaited()


def test_regression_cab_2767_cpi_admin_without_tenant(client_as_cpi_admin: TestClient) -> None:
    client = AsyncMock()
    client.search.return_value = {"hits": {"hits": []}}
    with patch(GET_CLIENT, return_value=client):
        response = client_as_cpi_admin.get(EVENTS, params={"limit": 100, "time_range_minutes": 10080})

    assert response.status_code == 200
    body = client.search.await_args.kwargs["body"]
    assert body["size"] == 100
    filters = body["query"]["bool"]["filter"]
    assert {"range": {"startTime": {"gte": "now-10080m"}}} in filters
    assert all("resource.attributes.tenant@id" not in item.get("term", {}) for item in filters)


def test_regression_cab_2767_tenant_admin_with_tenant(
    client_as_tenant_admin: TestClient, mock_user_tenant_admin: User
) -> None:
    client = AsyncMock()
    client.search.return_value = {"hits": {"hits": []}}
    with patch(GET_CLIENT, return_value=client):
        response = client_as_tenant_admin.get(EVENTS, params={"limit": 1, "time_range_minutes": 1})

    assert response.status_code == 200
    body = client.search.await_args.kwargs["body"]
    assert body["size"] == 1
    filters = body["query"]["bool"]["filter"]
    assert {"range": {"startTime": {"gte": "now-1m"}}} in filters
    assert {"term": {"resource.attributes.tenant@id": mock_user_tenant_admin.tenant_id}} in filters
