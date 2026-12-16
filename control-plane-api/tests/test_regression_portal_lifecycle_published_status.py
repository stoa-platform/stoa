"""A lifecycle publication keeps the catalog at ``ready``; the Portal must still offer Subscribe."""

from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles

from src.auth.dependencies import User, get_current_user
from src.database import get_db
from src.models.catalog import APICatalog
from src.models.gateway_deployment import GatewayDeployment
from src.models.gateway_instance import GatewayInstance
from src.routers import portal


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type: object, _compiler: object, **_kw: object) -> str:
    return "JSON"


# api_id -> (catalog status, portal_published, status shown in the Portal)
CATALOG = {
    "lifecycle-published": ("ready", True, "published"),
    "validated-only": ("ready", False, "ready"),
    "git-published": ("published", True, "published"),
    "deprecated": ("deprecated", True, "deprecated"),
}


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        for model in (APICatalog, GatewayInstance, GatewayDeployment):
            await connection.run_sync(model.__table__.create)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        for api_id, (status, published, _) in CATALOG.items():
            session.add(
                APICatalog(
                    id=uuid4(),
                    tenant_id="acme",
                    api_id=api_id,
                    api_name=api_id,
                    version="1.0.0",
                    status=status,
                    portal_published=published,
                    tags=[],
                    api_metadata={},
                )
            )
        await session.commit()

        app = FastAPI()
        app.include_router(portal.router)

        async def db_override() -> AsyncIterator[AsyncSession]:
            yield session

        app.dependency_overrides[get_db] = db_override
        app.dependency_overrides[get_current_user] = lambda: User(
            id="viewer", email="viewer@example.test", username="viewer", roles=["viewer"], tenant_id="acme"
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            yield http
    await engine.dispose()


@pytest.mark.parametrize("api_id", [api_id for api_id, (_, published, _) in CATALOG.items() if published])
async def test_regression_portal_lifecycle_published_status_detail(client: AsyncClient, api_id: str) -> None:
    response = await client.get(f"/v1/portal/apis/{api_id}")

    assert response.status_code == 200
    assert response.json()["status"] == CATALOG[api_id][2]


async def test_regression_portal_lifecycle_published_status_list(client: AsyncClient) -> None:
    response = await client.get("/v1/portal/apis", params={"include_unpromoted": True})

    assert response.status_code == 200
    assert {api["id"]: api["status"] for api in response.json()["apis"]} == {
        api_id: shown for api_id, (_, _, shown) in CATALOG.items()
    }


@pytest.mark.parametrize("status", ["published", "ready", "deprecated"])
async def test_regression_portal_lifecycle_published_status_filter(client: AsyncClient, status: str) -> None:
    response = await client.get("/v1/portal/apis", params={"include_unpromoted": True, "status": status})

    assert response.status_code == 200
    assert {api["id"] for api in response.json()["apis"]} == {
        api_id for api_id, (_, _, shown) in CATALOG.items() if shown == status
    }
