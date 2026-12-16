"""A key issued to an ``api_key`` application must open the gateway route it is subscribed to.

The Portal stores the key on the application and the catalog ``api_id`` on the subscription.
The gateway sends only the key and compares the answer with its route, keyed by catalog UUID.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles

from src.database import get_db
from src.models.catalog import APICatalog
from src.models.portal_application import PortalApplication, PortalAppStatus, SecurityProfile
from src.models.subscription import Subscription, SubscriptionStatus
from src.routers import subscriptions
from src.services.api_key import APIKeyService

ORDERS = UUID("90c34cbf-087f-45bf-9038-aceb49a7ade3")
BILLING = UUID("5f0e8a5e-2d7b-4f45-9a43-1b6f3c0e7d21")


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type: object, _compiler: object, **_kw: object) -> str:
    return "JSON"


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        for model in (APICatalog, PortalApplication, Subscription):
            await connection.run_sync(model.__table__.create)
    async with AsyncSession(engine, expire_on_commit=False) as db:
        for catalog_id, api_id in ((ORDERS, "orders"), (BILLING, "billing")):
            db.add(
                APICatalog(
                    id=catalog_id,
                    tenant_id="acme",
                    api_id=api_id,
                    api_name=api_id,
                    version="1.0.0",
                    status="ready",
                    portal_published=True,
                    tags=[],
                    api_metadata={},
                )
            )
        await db.commit()
        yield db
    await engine.dispose()


@pytest.fixture
async def client(session: AsyncSession) -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    app.include_router(subscriptions.router)

    async def db_override() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_db] = db_override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


async def add_application(session: AsyncSession, status: PortalAppStatus = PortalAppStatus.ACTIVE) -> tuple[str, str]:
    key, key_hash, prefix = APIKeyService.generate_key()
    app = PortalApplication(
        id=uuid4(),
        name="consumer-" + uuid4().hex,
        display_name="Consumer",
        owner_id="viewer",
        tenant_id="acme",
        status=status,
        security_profile=SecurityProfile.API_KEY,
        redirect_uris=[],
        api_key_hash=key_hash,
        api_key_prefix=prefix,
    )
    session.add(app)
    await session.commit()
    return key, str(app.id)


async def add_subscription(
    session: AsyncSession,
    application_id: str,
    api_id: str = "orders",
    status: SubscriptionStatus = SubscriptionStatus.ACTIVE,
    expires_at: datetime | None = None,
    api_key_hash: str | None = None,
) -> Subscription:
    subscription = Subscription(
        id=uuid4(),
        application_id=application_id,
        application_name="Consumer",
        subscriber_id="viewer",
        subscriber_email="viewer@example.test",
        api_id=api_id,
        api_name=api_id,
        api_version="1.0.0",
        tenant_id="acme",
        status=status,
        expires_at=expires_at,
        api_key_hash=api_key_hash,
    )
    session.add(subscription)
    await session.commit()
    return subscription


async def validate(client: AsyncClient, key: str) -> tuple[int, dict]:
    response = await client.post("/v1/subscriptions/validate-key", json={"api_key": key})
    return response.status_code, response.json()


async def test_regression_application_api_key_validation_resolves_route(
    client: AsyncClient, session: AsyncSession
) -> None:
    key, app_id = await add_application(session)
    await add_subscription(session, app_id, api_id="billing", status=SubscriptionStatus.REVOKED)
    subscription = await add_subscription(session, app_id)

    status, body = await validate(client, key)

    assert status == 200
    assert body["subscription_id"] == str(subscription.id)
    assert body["application_id"] == app_id
    assert body["tenant_id"] == "acme"
    assert body["api_id"] == str(ORDERS)
    assert "expires_at" in body


@pytest.mark.parametrize(
    "subscribed",
    [
        pytest.param([], id="no-subscription"),
        pytest.param([(SubscriptionStatus.PENDING, None)], id="pending"),
        pytest.param([(SubscriptionStatus.ACTIVE, -1)], id="expired"),
        pytest.param([(SubscriptionStatus.ACTIVE, None), (SubscriptionStatus.ACTIVE, 1)], id="ambiguous"),
    ],
)
async def test_regression_application_api_key_validation_refuses_without_single_active_subscription(
    client: AsyncClient, session: AsyncSession, subscribed: list[tuple[SubscriptionStatus, int | None]]
) -> None:
    key, app_id = await add_application(session)
    now = datetime.now(UTC).replace(tzinfo=None)
    for index, (status, days) in enumerate(subscribed):
        expires_at = None if days is None else now + timedelta(days=days)
        await add_subscription(
            session, app_id, api_id=("orders", "billing")[index], status=status, expires_at=expires_at
        )

    status, _ = await validate(client, key)

    assert status == 403


async def test_regression_application_api_key_validation_ignores_suspended_application(
    client: AsyncClient, session: AsyncSession
) -> None:
    key, app_id = await add_application(session, status=PortalAppStatus.SUSPENDED)
    await add_subscription(session, app_id)

    status, _ = await validate(client, key)

    assert status == 401


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        pytest.param("orders", str(ORDERS), id="catalog-api-id"),
        pytest.param(str(BILLING), str(BILLING), id="catalog-uuid"),
    ],
)
async def test_regression_application_api_key_validation_subscription_key_route_identity(
    client: AsyncClient, session: AsyncSession, stored: str, expected: str
) -> None:
    key, key_hash, _ = APIKeyService.generate_key()
    await add_subscription(session, str(uuid4()), api_id=stored, api_key_hash=key_hash)

    status, body = await validate(client, key)

    assert status == 200
    assert body["api_id"] == expected
