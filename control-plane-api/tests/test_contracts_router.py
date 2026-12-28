"""Tests for Contracts Router — CAB-1452

Covers: /v1/tenants/{tenant_id}/contracts (CRUD, bindings, MCP tools) and /v1/mcp/generated-tools.
"""

import json
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient, MockTransport, Request, Response
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.adapters.stoa.adapter import StoaGatewayAdapter
from src.database import Base, get_db
from src.models.contract import Contract, ProtocolBinding
from src.models.gateway_instance import GatewayInstance, GatewayInstanceStatus, GatewayType

CACHE_PATH = "src.routers.contracts.contract_cache"
ADAPTER_PATH = "src.routers.contracts.create_adapter_with_credentials"
GENERATOR_PATH = "src.routers.contracts.UacToolGenerator"
CONSUMER_QUOTA_POLICY = {
    "type": "consumer_quota",
    "config": {"consumers": [{"consumer_id": "reader", "rate_limit_per_minute": 5}]},
}


def _mock_contract(tenant_id: str = "acme") -> MagicMock:
    c = MagicMock()
    c.id = uuid4()
    c.tenant_id = tenant_id
    c.name = "payment-service"
    c.display_name = "Payment Service API"
    c.description = "API for processing payments"
    c.version = "1.0.0"
    c.status = "draft"
    c.openapi_spec_url = None
    c.schema_hash = None
    c.policies = None
    c.deprecated_at = None
    c.sunset_at = None
    c.replacement_contract_id = None
    c.deprecation_reason = None
    c.grace_period_days = None
    c.created_at = datetime.utcnow()
    c.updated_at = datetime.utcnow()
    c.created_by = "tenant-admin-user-id"
    return c


def _mock_binding(protocol: str = "rest", enabled: bool = False) -> MagicMock:
    b = MagicMock()
    b.protocol = protocol
    b.enabled = enabled
    b.endpoint = None
    b.playground_url = None
    b.tool_name = None
    b.operations = None
    b.proto_file_url = None
    b.topic_name = None
    b.traffic_24h = None
    b.generated_at = None
    b.generation_error = None
    return b


class TestCreateContract:
    """Tests for POST /v1/contracts."""

    def test_create_contract_success(self, app_with_tenant_admin, mock_db_session):
        _now = datetime.utcnow()
        no_conflict_result = MagicMock()
        no_conflict_result.scalar_one_or_none.return_value = None

        # _get_or_create_default_bindings will query and get empty → creates 5 bindings
        bindings_result = MagicMock()
        bindings_result.scalars.return_value.all.return_value = []

        mock_db_session.execute = AsyncMock(side_effect=[no_conflict_result, bindings_result])

        # Intercept db.add: when the Contract object is added, stamp its timestamps.
        from src.models.contract import Contract as ContractModel

        def _fake_add(obj: object) -> None:
            if isinstance(obj, ContractModel):
                obj.created_at = _now
                obj.updated_at = _now

        mock_db_session.add = MagicMock(side_effect=_fake_add)
        mock_db_session.flush = AsyncMock()

        mock_cache = AsyncMock()
        mock_cache.delete_by_prefix = AsyncMock()

        with patch(CACHE_PATH, mock_cache), TestClient(app_with_tenant_admin) as client:
            resp = client.post("/v1/tenants/acme/contracts", json={"name": "payment-service", "version": "1.0.0"})

        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "payment-service"
        assert data["tenant_id"] == "acme"
        assert data["status"] == "draft"

    def test_create_contract_409_duplicate_name(self, app_with_tenant_admin, mock_db_session):
        conflict_result = MagicMock()
        conflict_result.scalar_one_or_none.return_value = _mock_contract()
        mock_db_session.execute = AsyncMock(return_value=conflict_result)

        mock_cache = AsyncMock()
        mock_cache.delete_by_prefix = AsyncMock()

        with patch(CACHE_PATH, mock_cache), TestClient(app_with_tenant_admin) as client:
            resp = client.post("/v1/tenants/acme/contracts", json={"name": "payment-service"})

        assert resp.status_code == 409
        assert "already exists" in resp.json()["detail"]

    def test_create_contract_403_cross_tenant(self, app_with_tenant_admin, mock_db_session):
        """Tenant-admin user cannot create contracts in another tenant."""
        mock_cache = AsyncMock()
        with patch(CACHE_PATH, mock_cache), TestClient(app_with_tenant_admin) as client:
            resp = client.post("/v1/tenants/other-tenant/contracts", json={"name": "payment-service"})
        assert resp.status_code == 403
        assert "Access denied" in resp.json()["detail"]


class TestListContracts:
    """Tests for GET /v1/contracts."""

    def test_list_contracts_tenant_admin(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract()
        mock_cache = AsyncMock()
        mock_cache.get = AsyncMock(return_value=None)
        mock_cache.set = AsyncMock()

        count_result = MagicMock()
        count_result.scalar.return_value = 1

        list_result = MagicMock()
        list_result.scalars.return_value.all.return_value = [contract]

        bindings_result = MagicMock()
        bindings_result.scalars.return_value.all.return_value = [_mock_binding()]

        mock_db_session.execute = AsyncMock(side_effect=[count_result, list_result, bindings_result])

        with patch(CACHE_PATH, mock_cache), TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/tenants/acme/contracts")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1

    def test_list_contracts_uses_cache(self, app_with_tenant_admin, mock_db_session):
        from src.schemas.contract import ContractListResponse

        cached = ContractListResponse(items=[], total=0, page=1, page_size=20)
        mock_cache = AsyncMock()
        mock_cache.get = AsyncMock(return_value=cached)
        mock_cache.set = AsyncMock()

        with patch(CACHE_PATH, mock_cache), TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/tenants/acme/contracts")

        assert resp.status_code == 200
        mock_db_session.execute.assert_not_awaited()

    def test_list_contracts_cpi_admin(self, app_with_cpi_admin, mock_db_session):
        mock_cache = AsyncMock()
        mock_cache.get = AsyncMock(return_value=None)
        mock_cache.set = AsyncMock()

        count_result = MagicMock()
        count_result.scalar.return_value = 0

        list_result = MagicMock()
        list_result.scalars.return_value.all.return_value = []

        mock_db_session.execute = AsyncMock(side_effect=[count_result, list_result])

        with patch(CACHE_PATH, mock_cache), TestClient(app_with_cpi_admin) as client:
            resp = client.get("/v1/tenants/acme/contracts")

        assert resp.status_code == 200


class TestGetContract:
    """Tests for GET /v1/contracts/{contract_id}."""

    def test_get_contract_success(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="acme")

        contract_result = MagicMock()
        contract_result.scalar_one_or_none.return_value = contract

        bindings_result = MagicMock()
        bindings_result.scalars.return_value.all.return_value = [_mock_binding()]

        mock_db_session.execute = AsyncMock(side_effect=[contract_result, bindings_result])

        with TestClient(app_with_tenant_admin) as client:
            resp = client.get(f"/v1/tenants/acme/contracts/{contract.id}")

        assert resp.status_code == 200
        assert resp.json()["name"] == "payment-service"

    def test_get_contract_404(self, app_with_tenant_admin, mock_db_session):
        not_found = MagicMock()
        not_found.scalar_one_or_none.return_value = None
        mock_db_session.execute = AsyncMock(return_value=not_found)

        with TestClient(app_with_tenant_admin) as client:
            resp = client.get(f"/v1/tenants/acme/contracts/{uuid4()}")

        assert resp.status_code == 404

    def test_get_contract_403_cross_tenant(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="other-tenant")

        with TestClient(app_with_tenant_admin) as client:
            resp = client.get(f"/v1/tenants/other-tenant/contracts/{contract.id}")

        assert resp.status_code == 403


class TestUpdateContract:
    """Tests for PATCH /v1/contracts/{contract_id}."""

    def test_update_contract_success(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="acme")

        contract_result = MagicMock()
        contract_result.scalar_one_or_none.return_value = contract

        bindings_result = MagicMock()
        bindings_result.scalars.return_value.all.return_value = [_mock_binding()]

        mock_db_session.execute = AsyncMock(side_effect=[contract_result, bindings_result])
        mock_db_session.flush = AsyncMock()

        mock_cache = AsyncMock()
        mock_cache.delete_by_prefix = AsyncMock()

        with patch(CACHE_PATH, mock_cache), TestClient(app_with_tenant_admin) as client:
            resp = client.patch(f"/v1/tenants/acme/contracts/{contract.id}", json={"version": "2.0.0"})

        assert resp.status_code == 200

    @pytest.mark.parametrize(
        ("changes", "expected"),
        [
            ({"description": "Updated"}, [CONSUMER_QUOTA_POLICY]),
            ({"policies": [{"type": "jwt_validation", "config": {}}]}, [{"type": "jwt_validation", "config": {}}]),
            ({"policies": []}, []),
            ({"policies": None}, None),
        ],
        ids=["omitted", "replaced", "empty", "null"],
    )
    def test_update_contract_policies(self, app_with_tenant_admin, mock_db_session, changes, expected):
        contract = _mock_contract()
        contract.policies = [CONSUMER_QUOTA_POLICY]
        contract_result = MagicMock()
        contract_result.scalar_one_or_none.return_value = contract
        bindings_result = MagicMock()
        bindings_result.scalars.return_value.all.return_value = []
        mock_db_session.execute.side_effect = [contract_result, bindings_result]

        with patch(CACHE_PATH, AsyncMock()), TestClient(app_with_tenant_admin) as client:
            response = client.patch(f"/v1/tenants/acme/contracts/{contract.id}", json=changes)

        assert response.status_code == 200
        assert contract.policies == expected
        assert response.json()["policies"] == expected

    def test_update_contract_404(self, app_with_tenant_admin, mock_db_session):
        not_found = MagicMock()
        not_found.scalar_one_or_none.return_value = None
        mock_db_session.execute = AsyncMock(return_value=not_found)

        with TestClient(app_with_tenant_admin) as client:
            resp = client.patch(f"/v1/tenants/acme/contracts/{uuid4()}", json={"version": "2.0.0"})

        assert resp.status_code == 404

    def test_update_contract_403_cross_tenant(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="other-tenant")

        with TestClient(app_with_tenant_admin) as client:
            resp = client.patch(f"/v1/tenants/other-tenant/contracts/{contract.id}", json={"version": "2.0.0"})

        assert resp.status_code == 403


class TestDeleteContract:
    """Tests for DELETE /v1/contracts/{contract_id}."""

    def test_delete_contract_success(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="acme")
        contract_result = MagicMock()
        contract_result.scalar_one_or_none.return_value = contract
        mock_db_session.execute = AsyncMock(return_value=contract_result)
        mock_db_session.delete = AsyncMock()

        mock_cache = AsyncMock()
        mock_cache.delete_by_prefix = AsyncMock()

        with patch(CACHE_PATH, mock_cache), TestClient(app_with_tenant_admin) as client:
            resp = client.delete(f"/v1/tenants/acme/contracts/{contract.id}")

        assert resp.status_code == 204
        mock_db_session.delete.assert_awaited_once()

    def test_delete_contract_404(self, app_with_tenant_admin, mock_db_session):
        not_found = MagicMock()
        not_found.scalar_one_or_none.return_value = None
        mock_db_session.execute = AsyncMock(return_value=not_found)

        with TestClient(app_with_tenant_admin) as client:
            resp = client.delete(f"/v1/tenants/acme/contracts/{uuid4()}")

        assert resp.status_code == 404

    def test_delete_contract_403_cross_tenant(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="other-tenant")

        with TestClient(app_with_tenant_admin) as client:
            resp = client.delete(f"/v1/tenants/other-tenant/contracts/{contract.id}")

        assert resp.status_code == 403


class TestListBindings:
    """Tests for GET /v1/contracts/{contract_id}/bindings."""

    def test_list_bindings_success(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="acme")

        contract_result = MagicMock()
        contract_result.scalar_one_or_none.return_value = contract

        bindings_result = MagicMock()
        bindings_result.scalars.return_value.all.return_value = [
            _mock_binding("rest", True),
            _mock_binding("mcp", False),
        ]

        mock_db_session.execute = AsyncMock(side_effect=[contract_result, bindings_result])

        with TestClient(app_with_tenant_admin) as client:
            resp = client.get(f"/v1/tenants/acme/contracts/{contract.id}/bindings")

        assert resp.status_code == 200
        assert resp.json()["contract_name"] == "payment-service"

    def test_list_bindings_404(self, app_with_tenant_admin, mock_db_session):
        not_found = MagicMock()
        not_found.scalar_one_or_none.return_value = None
        mock_db_session.execute = AsyncMock(return_value=not_found)

        with TestClient(app_with_tenant_admin) as client:
            resp = client.get(f"/v1/tenants/acme/contracts/{uuid4()}/bindings")

        assert resp.status_code == 404


class TestEnableBinding:
    """Tests for POST /v1/contracts/{contract_id}/bindings."""

    def test_enable_binding_success(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="acme")

        contract_result = MagicMock()
        contract_result.scalar_one_or_none.return_value = contract

        binding_result = MagicMock()
        binding_result.scalar_one_or_none.return_value = None

        gw_result = MagicMock()
        gw_result.scalars.return_value.all.return_value = []

        mock_db_session.execute = AsyncMock(side_effect=[contract_result, binding_result, gw_result])
        mock_db_session.flush = AsyncMock()

        with patch(ADAPTER_PATH, MagicMock()), TestClient(app_with_tenant_admin) as client:
            resp = client.post(f"/v1/tenants/acme/contracts/{contract.id}/bindings", json={"protocol": "rest"})

        assert resp.status_code == 200
        assert resp.json()["protocol"] == "rest"
        assert resp.json()["status"] == "active"

    @pytest.mark.parametrize(
        "policy_fields",
        [
            pytest.param({"policies": [CONSUMER_QUOTA_POLICY]}, id="consumer-quota"),
            pytest.param({"policies": []}, id="empty"),
            pytest.param({}, id="omitted"),
        ],
    )
    async def test_enable_binding_sends_persisted_policies(self, app_with_tenant_admin, monkeypatch, policy_fields):
        for column in GatewayInstance.__table__.columns:
            if isinstance(column.type, JSONB):
                monkeypatch.setattr(column, "type", column.type.with_variant(JSON(), "sqlite"))

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        session_factory = async_sessionmaker(engine, expire_on_commit=False)

        async def override_get_db():
            async with session_factory.begin() as session:
                yield session

        monkeypatch.setitem(app_with_tenant_admin.dependency_overrides, get_db, override_get_db)
        gateway_requests: list[Request] = []

        def mock_gateway(request: Request) -> Response:
            gateway_requests.append(request)
            if request.method == "GET":
                return Response(404)
            return Response(201, json={"name": "payment-service"})

        try:
            tables = [Contract.__table__, ProtocolBinding.__table__, GatewayInstance.__table__]
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all, tables=tables)
            async with session_factory.begin() as session:
                session.add(
                    GatewayInstance(
                        name="test-stoa",
                        display_name="Test STOA gateway",
                        gateway_type=GatewayType.STOA,
                        status=GatewayInstanceStatus.ONLINE,
                        environment="test",
                        tenant_id="acme",
                        base_url="http://gateway.test",
                    )
                )

            async with (
                AsyncClient(transport=ASGITransport(app=app_with_tenant_admin), base_url="http://test") as client,
                AsyncClient(transport=MockTransport(mock_gateway), base_url="http://gateway.test") as gateway_client,
            ):
                adapter = StoaGatewayAdapter({"base_url": "http://gateway.test"})
                monkeypatch.setattr(adapter, "_client", gateway_client)
                with (
                    patch(CACHE_PATH, AsyncMock()),
                    patch(ADAPTER_PATH, AsyncMock(return_value=adapter)),
                    patch.object(adapter, "connect", new_callable=AsyncMock),
                    patch.object(adapter, "deploy_contract", wraps=adapter.deploy_contract) as deploy_contract,
                ):
                    contracts_url = "/v1/tenants/acme/contracts"
                    created = await client.post(contracts_url, json={"name": "payment-service", **policy_fields})
                    assert created.status_code == 201
                    assert created.json()["policies"] == policy_fields.get("policies")
                    contract_id = created.json()["id"]
                    enabled = await client.post(f"{contracts_url}/{contract_id}/bindings", json={"protocol": "rest"})

                assert enabled.status_code == 200
                deploy_contract.assert_awaited_once()
                # The adapter reads the contract, then writes it (CAB-3313).
                assert [request.method for request in gateway_requests] == ["GET", "POST"]
                request = gateway_requests[1]
                assert (request.method, request.url.path) == ("POST", "/admin/contracts")
                for payload in (deploy_contract.await_args.args[0], json.loads(request.content)):
                    assert ("policies" in payload) == ("policies" in policy_fields)
                    assert payload.get("policies") == policy_fields.get("policies")
        finally:
            await engine.dispose()

    def test_enable_binding_404(self, app_with_tenant_admin, mock_db_session):
        not_found = MagicMock()
        not_found.scalar_one_or_none.return_value = None
        mock_db_session.execute = AsyncMock(return_value=not_found)

        with TestClient(app_with_tenant_admin) as client:
            resp = client.post(f"/v1/tenants/acme/contracts/{uuid4()}/bindings", json={"protocol": "rest"})

        assert resp.status_code == 404

    def test_enable_binding_409_already_enabled(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="acme")
        binding = _mock_binding("rest", enabled=True)

        contract_result = MagicMock()
        contract_result.scalar_one_or_none.return_value = contract

        binding_result = MagicMock()
        binding_result.scalar_one_or_none.return_value = binding

        mock_db_session.execute = AsyncMock(side_effect=[contract_result, binding_result])

        with TestClient(app_with_tenant_admin) as client:
            resp = client.post(f"/v1/tenants/acme/contracts/{contract.id}/bindings", json={"protocol": "rest"})

        assert resp.status_code == 409


class TestDisableBinding:
    """Tests for DELETE /v1/contracts/{contract_id}/bindings/{protocol}."""

    def test_disable_binding_success(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="acme")
        binding = _mock_binding("rest", enabled=True)

        contract_result = MagicMock()
        contract_result.scalar_one_or_none.return_value = contract

        binding_result = MagicMock()
        binding_result.scalar_one_or_none.return_value = binding

        mock_db_session.execute = AsyncMock(side_effect=[contract_result, binding_result])
        mock_db_session.flush = AsyncMock()

        with TestClient(app_with_tenant_admin) as client:
            resp = client.delete(f"/v1/tenants/acme/contracts/{contract.id}/bindings/rest")

        assert resp.status_code == 200
        assert resp.json()["status"] == "disabled"

    def test_disable_binding_404_binding_not_found(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="acme")

        contract_result = MagicMock()
        contract_result.scalar_one_or_none.return_value = contract

        binding_result = MagicMock()
        binding_result.scalar_one_or_none.return_value = None

        mock_db_session.execute = AsyncMock(side_effect=[contract_result, binding_result])

        with TestClient(app_with_tenant_admin) as client:
            resp = client.delete(f"/v1/tenants/acme/contracts/{contract.id}/bindings/rest")

        assert resp.status_code == 404

    def test_disable_binding_409_already_disabled(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="acme")
        binding = _mock_binding("rest", enabled=False)

        contract_result = MagicMock()
        contract_result.scalar_one_or_none.return_value = contract

        binding_result = MagicMock()
        binding_result.scalar_one_or_none.return_value = binding

        mock_db_session.execute = AsyncMock(side_effect=[contract_result, binding_result])

        with TestClient(app_with_tenant_admin) as client:
            resp = client.delete(f"/v1/tenants/acme/contracts/{contract.id}/bindings/rest")

        assert resp.status_code == 409


class TestGenerateMcpTools:
    """Tests for POST /v1/contracts/{contract_id}/mcp-tools/generate."""

    def test_generate_mcp_tools_success(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="acme")
        contract_result = MagicMock()
        contract_result.scalars.return_value.first.return_value = contract
        mock_db_session.execute = AsyncMock(return_value=contract_result)

        mock_generator = MagicMock()
        mock_generator.generate_tools = AsyncMock(return_value=[])

        with patch(GENERATOR_PATH, return_value=mock_generator), TestClient(app_with_tenant_admin) as client:
            resp = client.post(f"/v1/tenants/acme/contracts/{contract.id}/mcp-tools/generate")

        assert resp.status_code == 200
        assert resp.json()["generated"] == 0

    def test_generate_mcp_tools_404(self, app_with_tenant_admin, mock_db_session):
        not_found = MagicMock()
        not_found.scalars.return_value.first.return_value = None
        mock_db_session.execute = AsyncMock(return_value=not_found)

        with TestClient(app_with_tenant_admin) as client:
            resp = client.post(f"/v1/tenants/acme/contracts/{uuid4()}/mcp-tools/generate")

        assert resp.status_code == 404

    def test_generate_mcp_tools_403_cross_tenant(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="other-tenant")

        with TestClient(app_with_tenant_admin) as client:
            resp = client.post(f"/v1/tenants/other-tenant/contracts/{contract.id}/mcp-tools/generate")

        assert resp.status_code == 403


class TestListMcpTools:
    """Tests for GET /v1/contracts/{contract_id}/mcp-tools."""

    def test_list_mcp_tools_success(self, app_with_tenant_admin, mock_db_session):
        contract = _mock_contract(tenant_id="acme")
        contract_result = MagicMock()
        contract_result.scalars.return_value.first.return_value = contract
        mock_db_session.execute = AsyncMock(return_value=contract_result)

        mock_generator = MagicMock()
        mock_generator.get_tools_for_contract = AsyncMock(return_value=[])

        with patch(GENERATOR_PATH, return_value=mock_generator), TestClient(app_with_tenant_admin) as client:
            resp = client.get(f"/v1/tenants/acme/contracts/{contract.id}/mcp-tools")

        assert resp.status_code == 200
        assert resp.json()["contract_name"] == "payment-service"

    def test_list_mcp_tools_404(self, app_with_tenant_admin, mock_db_session):
        not_found = MagicMock()
        not_found.scalars.return_value.first.return_value = None
        mock_db_session.execute = AsyncMock(return_value=not_found)

        with TestClient(app_with_tenant_admin) as client:
            resp = client.get(f"/v1/tenants/acme/contracts/{uuid4()}/mcp-tools")

        assert resp.status_code == 404


class TestGetTenantTools:
    """Tests for GET /v1/mcp/generated-tools (discovery router)."""

    def test_get_tenant_tools_success(self, app_with_tenant_admin, mock_db_session):
        mock_generator = MagicMock()
        mock_generator.get_tools_for_tenant = AsyncMock(return_value=[])

        with patch(GENERATOR_PATH, return_value=mock_generator), TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/mcp/generated-tools?tenant_id=acme")

        assert resp.status_code == 200
        assert resp.json()["tenant_id"] == "acme"
        assert resp.json()["total"] == 0

    def test_get_tenant_tools_403_cross_tenant(self, app_with_tenant_admin, mock_db_session):
        with TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/mcp/generated-tools?tenant_id=other-tenant")

        assert resp.status_code == 403

    def test_get_tenant_tools_cpi_admin_any_tenant(self, app_with_cpi_admin, mock_db_session):
        mock_generator = MagicMock()
        mock_generator.get_tools_for_tenant = AsyncMock(return_value=[])

        with patch(GENERATOR_PATH, return_value=mock_generator), TestClient(app_with_cpi_admin) as client:
            resp = client.get("/v1/mcp/generated-tools?tenant_id=any-tenant")

        assert resp.status_code == 200
