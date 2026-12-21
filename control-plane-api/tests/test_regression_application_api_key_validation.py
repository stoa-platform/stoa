"""A key issued to an ``api_key`` application must open the gateway route it is subscribed to.

The Portal stores the key on the application and the catalog ``api_id`` on the subscription.
The gateway sends only the key and compares the answer with its route, keyed by catalog UUID.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles

from src.auth import User, get_current_user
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
def caller() -> User:
    return User(id="viewer", username="viewer", email="viewer@example.test", tenant_id="acme", roles=["viewer"])


@pytest.fixture
async def client(session: AsyncSession, caller: User, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    app.include_router(subscriptions.router)

    async def db_override() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_current_user] = lambda: caller
    for name in ("emit_subscription_created", "emit_subscription_approved", "provision_on_approval"):
        monkeypatch.setattr(subscriptions, name, AsyncMock())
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
    tenant_id: str = "acme",
    subscriber_id: str = "viewer",
) -> Subscription:
    subscription = Subscription(
        id=uuid4(),
        application_id=application_id,
        application_name="Consumer",
        subscriber_id=subscriber_id,
        subscriber_email="viewer@example.test",
        api_id=api_id,
        api_name=api_id,
        api_version="1.0.0",
        tenant_id=tenant_id,
        status=status,
        expires_at=expires_at,
        api_key_hash=api_key_hash,
    )
    session.add(subscription)
    await session.commit()
    return subscription


@pytest.fixture
def validate(gateway_key_headers: dict[str, str]):
    url = "/v1/subscriptions/validate-key"

    async def post(client: AsyncClient, key: str) -> tuple[int, dict]:
        response = await client.post(url, json={"api_key": key}, headers=gateway_key_headers)
        return response.status_code, response.json()

    return post


async def test_regression_application_api_key_validation_resolves_route(
    client: AsyncClient, session: AsyncSession, validate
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
    client: AsyncClient, session: AsyncSession, validate, subscribed: list[tuple[SubscriptionStatus, int | None]]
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
    client: AsyncClient, session: AsyncSession, validate
) -> None:
    key, app_id = await add_application(session, status=PortalAppStatus.SUSPENDED)
    await add_subscription(session, app_id)

    status, body = await validate(client, key)

    assert status == 401
    assert body["detail"] == "API key not found"


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        pytest.param("orders", str(ORDERS), id="catalog-api-id"),
        pytest.param(str(BILLING), str(BILLING), id="catalog-uuid"),
    ],
)
async def test_regression_application_api_key_validation_subscription_key_route_identity(
    client: AsyncClient, session: AsyncSession, validate, stored: str, expected: str
) -> None:
    key, key_hash, _ = APIKeyService.generate_key()
    await add_subscription(session, str(uuid4()), api_id=stored, api_key_hash=key_hash)

    status, body = await validate(client, key)

    assert status == 200
    assert body["api_id"] == expected


async def subscribe(client: AsyncClient, app_id: str, tenant_id: str) -> Response:
    return await client.post(
        "/v1/subscriptions",
        json={
            "application_id": app_id,
            "application_name": "Consumer",
            "api_id": "orders",
            "api_name": "Orders",
            "api_version": "1.0.0",
            "tenant_id": tenant_id,
        },
    )


@pytest.mark.parametrize(
    ("tenant", "role", "existing"),
    [
        pytest.param("other", "tenant-admin", False, id="foreign-admin"),
        pytest.param("other", "cpi-admin", False, id="platform-admin-wrong-tenant"),
        pytest.param("acme", "viewer", False, id="non-owner"),
        pytest.param("acme", "devops", False, id="non-owner-devops"),
        pytest.param("other", "tenant-admin", True, id="foreign-admin-duplicate"),
    ],
)
async def test_regression_subscription_denies_unauthorized_creation(
    client: AsyncClient, session: AsyncSession, caller: User, tenant: str, role: str, existing: bool
) -> None:
    _, app_id = await add_application(session)
    if existing:
        await add_subscription(session, app_id)
    caller.id = "different-user"  # A matching username is not proof of ownership.
    caller.tenant_id = tenant
    caller.roles = [role]

    response = await subscribe(client, app_id, tenant)

    assert response.status_code == 403


@pytest.mark.parametrize(("tenant", "subscriber"), [("other", "viewer"), ("acme", "different-user")])
async def test_regression_subscription_rejects_foreign_binding(
    client: AsyncClient, session: AsyncSession, validate, tenant: str, subscriber: str
) -> None:
    key, app_id = await add_application(session)
    await add_subscription(session, app_id, tenant_id=tenant, subscriber_id=subscriber)

    status, _ = await validate(client, key)

    assert status == 403


async def test_regression_subscription_owner_key_ignores_foreign_rows(
    client: AsyncClient, session: AsyncSession, validate
) -> None:
    key, app_id = await add_application(session)
    await add_subscription(session, app_id, api_id="billing", tenant_id="other")
    await add_subscription(session, app_id, api_id="inventory", subscriber_id="different-user")
    created = await subscribe(client, app_id, "acme")
    assert created.status_code == 201

    status, body = await validate(client, key)

    assert status == 200
    assert body["subscription_id"] == created.json()["id"]
    assert body["tenant_id"] == "acme"
    assert body["subscriber_id"] == "viewer"
    assert body["api_id"] == str(ORDERS)


@pytest.mark.parametrize("plan_id", [None, str(uuid4())], ids=["default", "with-plan"])
async def test_regression_demo_key_requires_ready_catalog_route(session, client, validate, plan_id: str | None) -> None:
    key, app_id = await add_application(session)
    application = await session.get(PortalApplication, UUID(app_id))
    application.tenant_id = "demo-client"
    catalog = await session.get(APICatalog, ORDERS)
    catalog.tenant_id = "demo-client"
    catalog.api_id = "demo-api-client"
    sub = await add_subscription(session, app_id, api_id=catalog.api_id, tenant_id=catalog.tenant_id)
    sub.plan_id = plan_id
    for status, route in (("failed", str(ORDERS)), ("ready", str(BILLING)), ("provisioning", None)):
        sub.provisioning_status = status
        sub.gateway_app_id = route
        await session.commit()
        assert (await validate(client, key))[0] == 403
    sub.gateway_app_id = str(ORDERS)
    sub.provisioning_status = "ready"
    await session.commit()
    status, payload = await validate(client, key)
    assert status == 200 and payload["api_id"] == str(ORDERS)
