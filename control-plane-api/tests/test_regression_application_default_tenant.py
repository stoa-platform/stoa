"""The Portal creates applications without a tenant; they must belong to the caller's tenant."""

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles

from src.auth.dependencies import User, get_current_user
from src.database import get_db
from src.models.portal_application import PortalApplication
from src.routers import portal_applications


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type: object, _compiler: object, **_kw: object) -> str:
    return "JSON"


@pytest.fixture
async def client(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[AsyncClient, AsyncMock]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(PortalApplication.__table__.create)
    create_client = AsyncMock(return_value={"client_id": "client", "id": "client-uuid", "client_secret": None})
    monkeypatch.setattr(portal_applications.keycloak_service, "create_client", create_client)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        app = FastAPI()
        app.include_router(portal_applications.router)

        async def db_override() -> AsyncIterator[AsyncSession]:
            yield session

        app.dependency_overrides[get_db] = db_override
        app.dependency_overrides[get_current_user] = lambda: User(
            id="viewer", email="viewer@example.test", username="viewer", roles=["viewer"], tenant_id="acme"
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            yield http, create_client
    await engine.dispose()


@pytest.mark.parametrize("profile", ["api_key", "oauth2_public"])
@pytest.mark.parametrize(("requested", "expected"), [(None, "acme"), ("acme", "acme")])
async def test_regression_application_default_tenant(
    client: tuple[AsyncClient, AsyncMock], profile: str, requested: str | None, expected: str
) -> None:
    http, create_client = client
    body = {"name": "consumer", "display_name": "Consumer", "security_profile": profile}
    if requested:
        body["tenant_id"] = requested

    response = await http.post("/v1/applications", json=body)

    assert response.status_code == 200
    assert response.json()["tenant_id"] == expected
    listed = await http.get("/v1/applications")
    assert listed.status_code == 200
    assert [item["tenant_id"] for item in listed.json()["items"]] == [expected]
    if profile == "oauth2_public":
        assert create_client.await_args.kwargs["tenant_id"] == expected


@pytest.mark.parametrize("profile", ["api_key", "oauth2_public"])
async def test_regression_cab_3050_rejects_unauthorized_tenant(
    client: tuple[AsyncClient, AsyncMock], profile: str
) -> None:
    http, create_client = client
    response = await http.post(
        "/v1/applications",
        json={"name": "consumer", "display_name": "Consumer", "security_profile": profile, "tenant_id": "partner"},
    )

    assert response.status_code == 403
    listed = await http.get("/v1/applications")
    assert listed.status_code == 200
    assert listed.json()["items"] == []
    assert listed.json()["total"] == 0
    create_client.assert_not_awaited()
