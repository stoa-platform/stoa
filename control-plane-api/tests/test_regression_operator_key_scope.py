"""The operator header and the gateway header each accept their own key list.

``X-Operator-Key`` is checked against ``OPERATOR_API_KEYS`` and the
service-to-service headers against ``GATEWAY_API_KEYS``. No key is valid for
both, and an empty ``OPERATOR_API_KEYS`` disables the operator header.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.routing import APIRoute
from pydantic import SecretStr

from src.config import Settings, settings
from src.database import get_db

GATEWAY_KEY = "synthetic-gateway-key"
OPERATOR_KEY = "synthetic-operator-key"
UNKNOWN_ID = "00000000-0000-0000-0000-000000000000"

# Routes called by the STOA operator, plus tenant administration.
OPERATOR_ROUTES = [
    ("GET", "/v1/admin/gateways"),
    ("POST", "/v1/admin/gateways"),
    ("DELETE", f"/v1/admin/gateways/{UNKNOWN_ID}"),
    ("POST", f"/v1/admin/gateways/{UNKNOWN_ID}/health"),
    ("POST", "/v1/admin/deployments"),
    ("DELETE", f"/v1/admin/deployments/{UNKNOWN_ID}"),
    ("POST", f"/v1/admin/deployments/{UNKNOWN_ID}/sync"),
    ("GET", "/v1/tenants"),
    ("POST", "/v1/tenants"),
    ("DELETE", f"/v1/tenants/{UNKNOWN_ID}"),
]

GATEWAY_ROUTES = [
    ("GET", "/v1/internal/gateways/routes", "X-Gateway-Key", None),
    ("GET", "/v1/internal/catalog/apis", "X-Gateway-Key", None),
    ("GET", "/v1/internal/external-mcp-servers", "X-Gateway-Key", None),
    (
        "POST",
        "/v1/internal/gateways/register",
        "X-Gateway-Key",
        {"hostname": "gw", "mode": "edge-mcp", "version": "1", "environment": "dev", "admin_url": "http://gw:8080"},
    ),
    ("POST", "/v1/usage/record", "X-API-Key", {"tenant_id": "acme", "subscription_id": "sub-1"}),
]


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setattr(settings, "GATEWAY_API_KEYS", GATEWAY_KEY)
    monkeypatch.setattr(settings, "OPERATOR_API_KEYS", SecretStr(OPERATOR_KEY))
    monkeypatch.setattr(settings, "STOA_DISABLE_AUTH", False)


@pytest.fixture
async def api(app, async_client, mock_db_session):
    async def override_get_db():
        yield mock_db_session

    app.dependency_overrides[get_db] = override_get_db
    return async_client


def _admin_routes(app) -> list[tuple[str, str]]:
    """Every /v1/admin and /v1/tenants route, with a placeholder for each path parameter."""
    found = []
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path.startswith(("/v1/admin", "/v1/tenants")):
            path = route.path
            for name in route.param_convertors:
                path = path.replace(f"{{{name}}}", UNKNOWN_ID)
            found.extend((method, path) for method in sorted(route.methods))
    return found


@pytest.mark.parametrize("header", ["X-Operator-Key", "X-Gateway-Key"])
@pytest.mark.parametrize(("method", "path"), OPERATOR_ROUTES)
async def test_gateway_key_is_refused_on_operator_routes(api, header, method, path):
    response = await api.request(method, path, headers={header: GATEWAY_KEY})

    assert response.status_code == 401


@pytest.mark.parametrize("header", ["X-Operator-Key", "X-Gateway-Key"])
async def test_gateway_key_grants_nothing_on_any_admin_route(app, api, header):
    """On every admin route, the gateway key gets the answer of a call without credentials."""
    routes = _admin_routes(app)
    assert set(OPERATOR_ROUTES) <= set(routes)

    changed = []
    for method, path in routes:
        anonymous = await api.request(method, path)
        with_key = await api.request(method, path, headers={header: GATEWAY_KEY})
        if with_key.status_code != anonymous.status_code or with_key.is_success:
            changed.append((method, path, anonymous.status_code, with_key.status_code))

    assert changed == []


async def test_operator_key_opens_an_admin_route(api):
    with patch("src.routers.gateway_instances.GatewayInstanceService") as service:
        service.return_value.list = AsyncMock(return_value=([], 0))
        response = await api.get("/v1/admin/gateways", headers={"X-Operator-Key": OPERATOR_KEY})

    assert response.status_code == 200


@pytest.mark.parametrize("configured", ["", "  ", " , "])
@pytest.mark.parametrize("presented", [GATEWAY_KEY, OPERATOR_KEY, "", " "])
async def test_operator_header_is_disabled_without_operator_keys(api, monkeypatch, configured, presented):
    monkeypatch.setattr(settings, "OPERATOR_API_KEYS", SecretStr(configured))

    response = await api.get("/v1/admin/gateways", headers={"X-Operator-Key": presented})

    assert response.status_code == 401


@pytest.mark.parametrize(("method", "path", "header", "body"), GATEWAY_ROUTES)
async def test_operator_key_is_refused_on_gateway_routes(api, method, path, header, body):
    response = await api.request(method, path, headers={header: OPERATOR_KEY}, json=body)

    assert response.status_code == 401


async def test_key_listed_twice_only_keeps_the_gateway_scope(api, monkeypatch):
    monkeypatch.setattr(settings, "OPERATOR_API_KEYS", SecretStr(f"{GATEWAY_KEY},{OPERATOR_KEY}"))

    response = await api.get("/v1/admin/gateways", headers={"X-Operator-Key": GATEWAY_KEY})

    assert response.status_code == 401
    assert settings.operator_api_keys_list == [OPERATOR_KEY]
    assert settings.gateway_api_keys_list == [GATEWAY_KEY]


def test_operator_keys_are_read_from_the_environment_and_never_printed(monkeypatch, caplog):
    monkeypatch.setenv("GATEWAY_API_KEYS", GATEWAY_KEY)
    monkeypatch.setenv("OPERATOR_API_KEYS", f" {OPERATOR_KEY} ,{GATEWAY_KEY},")

    with caplog.at_level("ERROR", logger="src.config"):
        loaded = Settings()

    assert loaded.operator_api_keys_list == [OPERATOR_KEY]
    assert "OPERATOR_API_KEYS" in caplog.text
    for text in (caplog.text, repr(loaded.OPERATOR_API_KEYS), str(loaded.model_dump())):
        assert OPERATOR_KEY not in text
    assert GATEWAY_KEY not in caplog.text
