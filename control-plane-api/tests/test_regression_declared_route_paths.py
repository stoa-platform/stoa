"""Regression tests for the declared paths sent with each gateway route."""

import json
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest

from src.adapters.stoa import StoaGatewayAdapter
from src.services.gitops_writer.models import ApiCreatePayload
from src.services.gitops_writer.writer import _openapi_spec_for_payload

CREATED_WITHOUT_SPEC = _openapi_spec_for_payload(
    ApiCreatePayload(api_name="orders", display_name="Orders", version="1.0.0", backend_url="http://orders:8080")
)
OPERATION = {"get": {"responses": {"200": {"description": "OK"}}}}


@pytest.mark.parametrize(
    ("openapi_spec", "expected"),
    [
        ({"paths": {"/orders": OPERATION, "/orders/{id}": OPERATION}}, ["/orders", "/orders/{id}"]),
        ({"paths": {**CREATED_WITHOUT_SPEC["paths"], "/orders": OPERATION}}, ["/orders"]),
        ({"paths": {"/orders": None, "orders": OPERATION, "x-owner": "team"}}, ["/orders"]),
        (CREATED_WITHOUT_SPEC, None),
        # The desired state holds the catalog metadata when the API has no spec.
        ({"backend_url": "http://orders:8080"}, None),
        ({"paths": {}}, None),
        ({"paths": ["/orders"]}, None),
        (None, None),
    ],
    ids=["declared", "generated-then-edited", "malformed", "generated", "metadata", "empty", "list", "missing"],
)
async def test_regression_push_and_reload_both_send_declared_paths(
    async_client: httpx.AsyncClient,
    gateway_key_headers: dict[str, str],
    openapi_spec: dict | None,
    expected: list[str] | None,
) -> None:
    state = {
        "api_catalog_id": "catalog-id",
        "api_id": "orders",
        "backend_url": "http://orders:8080",
        "tenant_id": "acme",
        "openapi_spec": openapi_spec,
    }
    pushed: list[dict] = []

    def gateway(request: httpx.Request) -> httpx.Response:
        pushed.append(json.loads(request.content))
        return httpx.Response(201, json={"id": "catalog-id"})

    adapter = StoaGatewayAdapter({"base_url": "http://gateway.test"})
    async with httpx.AsyncClient(base_url="http://gateway.test", transport=httpx.MockTransport(gateway)) as client:
        with patch.object(adapter, "_client", client):
            result = await adapter.sync_api(state, tenant_id="acme")

    deployment = MagicMock(id=uuid4(), gateway_instance_id=uuid4(), desired_generation=1, desired_state=state)
    with patch("src.routers.gateway_internal.GatewayDeploymentRepository") as repo:
        repo.return_value.list_by_statuses = AsyncMock(return_value=[deployment])
        response = await async_client.get("/v1/internal/gateways/routes", headers=gateway_key_headers)

    assert result.success, result.error
    assert response.status_code == 200
    assert [route.get("declared_paths") for route in (*pushed, *response.json())] == [expected, expected]
