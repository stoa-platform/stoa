# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Chat tools, MCP subscriptions and applications stay inside the tenant of the user."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models.mcp_subscription import MCPServerStatus
from src.services.chat_tools import execute_tool
from src.services.keycloak_service import client_belongs_to_tenant

ID = "00000000-0000-4000-8000-000000000001"


def _api(tenant_id: str, published: bool = True, audience: str = "public") -> SimpleNamespace:
    fields = dict.fromkeys(("version", "description", "status", "category", "base_url"))
    return SimpleNamespace(
        id=ID, name="pets", tenant_id=tenant_id, portal_published=published, audience=audience, **fields
    )


@pytest.mark.parametrize(
    ("api", "role", "visible"),
    [
        (_api("acme", published=False), "devops", True),
        (_api("globex"), "devops", True),
        (_api("globex", published=False), "devops", False),
        (_api("globex", audience="partner"), "viewer", False),
        (_api("globex", published=False), "cpi-admin", True),
    ],
)
async def test_regression_api_detail_and_subscription(api, role: str, visible: bool) -> None:
    call = {"tenant_id": api.tenant_id, "api_id": "pets"}
    user = {"user_roles": [role], "user_id": "u1", "tenant_id": "acme"}
    with (
        patch("src.repositories.catalog.CatalogRepository") as catalog,
        patch("src.repositories.subscription.SubscriptionRepository") as subscriptions,
    ):
        catalog.return_value.get_api_by_id = AsyncMock(return_value=api)
        subscriptions.return_value.get_by_application_and_api = AsyncMock(return_value=None)
        create = subscriptions.return_value.create = AsyncMock()
        assert ("error" not in json.loads(await execute_tool("get_api_detail", call, AsyncMock(), **user))) is visible
        await execute_tool("subscribe_api", call, AsyncMock(), **user)
        assert create.called is (visible and role != "viewer")


@pytest.mark.parametrize(("role", "names"), [("devops", ["own", "shared"]), ("cpi-admin", ["own", "shared", "other"])])
async def test_regression_gateways_and_deployments(role: str, names: list[str]) -> None:
    owners = {"own": "acme", "shared": None, "other": "globex"}
    gateways = [SimpleNamespace(id=n, name=n, tenant_id=t, visibility=None) for n, t in owners.items()]
    user = {"user_roles": [role], "tenant_id": "acme"}
    with (
        patch("src.repositories.gateway_instance.GatewayInstanceRepository") as gateway_repo,
        patch("src.repositories.gateway_deployment.GatewayDeploymentRepository") as deployment_repo,
    ):
        gateway_repo.return_value.list_all = AsyncMock(return_value=(gateways, 3))
        deployments = deployment_repo.return_value.list_all = AsyncMock(return_value=([], 0))
        result = json.loads(await execute_tool("list_gateway_instances", {}, AsyncMock(), **user))
        await execute_tool("list_deployments", {}, AsyncMock(), **user)
    assert [i["name"] for i in result["instances"]] == names
    assert deployments.call_args.kwargs["tenant_id"] == (None if role == "cpi-admin" else "acme")


async def test_regression_tools_need_a_tenant() -> None:
    result = await execute_tool("list_deployments", {}, AsyncMock(), user_roles=["devops"], tenant_id=None)
    assert json.loads(result) == {"error": "Tenant context required"}


def test_regression_mcp_server_of_another_tenant(app_with_tenant_admin: FastAPI) -> None:
    server = MagicMock(tenant_id="globex", visibility=None, status=MCPServerStatus.ACTIVE)
    with patch("src.routers.mcp.MCPServerRepository") as repo:
        repo.return_value.get_by_id = AsyncMock(return_value=server)
        response = TestClient(app_with_tenant_admin).post("/v1/mcp/subscriptions", json={"server_id": ID})
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        ({"tenant_id": "acme"}, True),
        ({"tenant_id": ["acme"]}, True),
        ({"tenant_id": "acme-corp"}, False),
        ({"tenant_id": ["acme-corp"]}, False),
        ({}, True),
    ],
)
def test_regression_client_owner_comes_before_its_name(attributes: dict, expected: bool) -> None:
    assert client_belongs_to_tenant({"clientId": "acme-corp-app", "attributes": attributes}, "acme") is expected


def test_regression_personal_service_accounts_are_not_applications(app_with_tenant_admin: FastAPI) -> None:
    account = {
        "id": ID,
        "clientId": "sa-acme-owner-desktop",
        "attributes": {"tenant_id": "acme", "owner_user_id": "someone-else", "service_account_type": "mcp"},
    }
    application = {"id": "app-1", "clientId": "acme-app", "attributes": {"tenant_id": "acme"}}
    url = "/v1/tenants/acme/applications"
    with patch("src.routers.applications.keycloak_service") as keycloak:
        keycloak.get_clients = AsyncMock(return_value=[account, application])
        keycloak.get_client_by_id = AsyncMock(return_value=account)
        keycloak.regenerate_client_secret = AsyncMock()
        keycloak.delete_client = AsyncMock()
        client = TestClient(app_with_tenant_admin)
        assert [item["id"] for item in client.get(url).json()["items"]] == ["app-1"]
        assert client.get(f"{url}/{ID}").status_code == 404
        assert client.post(f"{url}/{ID}/regenerate-secret").status_code == 404
        assert client.delete(f"{url}/{ID}").status_code == 404
    keycloak.regenerate_client_secret.assert_not_awaited()
    keycloak.delete_client.assert_not_awaited()
