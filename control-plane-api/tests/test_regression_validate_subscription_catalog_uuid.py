# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""The gateway validates OAuth subscriptions with the catalog UUID of the route.

Portal subscriptions store the catalog slug. Real PostgreSQL rows exercise the lookup,
because a mocked repository returned a subscription whatever identifier it received.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import get_db
from src.models.catalog import APICatalog
from src.models.subscription import Subscription, SubscriptionStatus

pytestmark = pytest.mark.integration

CLIENT = "portal-client"
SLUG = "orders"
NOW = datetime.now(UTC).replace(tzinfo=None)


class Gateway:
    """Seed rows, then ask the endpoint what the gateway asks."""

    def __init__(self, db: AsyncSession, client: AsyncClient, headers: dict[str, str]) -> None:
        self.db, self.client, self.headers = db, client, headers

    async def publish(self, tenant: str = "acme", slug: str = SLUG, deleted: bool = False) -> str:
        entry = APICatalog(id=uuid4(), tenant_id=tenant, api_id=slug, api_name=slug, api_metadata={})
        entry.deleted_at = datetime.now(UTC) if deleted else None
        self.db.add(entry)
        await self.db.flush()
        return str(entry.id)

    async def subscribe(self, api_id: str = SLUG, tenant: str = "acme", **fields: Any) -> str:
        values: dict[str, Any] = {"status": SubscriptionStatus.ACTIVE, "oauth_client_id": CLIENT, **fields}
        sub = Subscription(
            id=uuid4(),
            tenant_id=tenant,
            api_id=api_id,
            api_name="Orders",
            api_version="1",
            application_id="orders-app",
            application_name="Orders",
            subscriber_id="subscriber",
            subscriber_email="subscriber@example.invalid",
            **values,
        )
        self.db.add(sub)
        await self.db.flush()
        return str(sub.id)

    async def validate(self, api_id: str) -> Response:
        return await self.client.post(
            "/v1/subscriptions/validate-subscription",
            headers=self.headers,
            json={"oauth_client_id": CLIENT, "api_id": api_id},
        )


@pytest.fixture
async def gateway(
    app: FastAPI,
    async_client: AsyncClient,
    integration_db: AsyncSession,
    gateway_key_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> Gateway:
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: integration_db)
    return Gateway(integration_db, async_client, gateway_key_headers)


async def test_regression_validate_subscription_accepts_catalog_uuid(gateway: Gateway) -> None:
    route_id = await gateway.publish()
    subscription_id = await gateway.subscribe()

    response = await gateway.validate(route_id)

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["subscription_id"] == subscription_id
    assert data["tenant_id"] == "acme"
    # The gateway refuses the call unless this is the identifier of its route.
    assert data["api_id"] == route_id


async def test_regression_validate_subscription_accepts_subscription_stored_by_uuid(gateway: Gateway) -> None:
    route_id = await gateway.publish()
    subscription_id = await gateway.subscribe(api_id=route_id)

    response = await gateway.validate(route_id)

    assert response.status_code == 200, response.text
    assert (response.json()["subscription_id"], response.json()["api_id"]) == (subscription_id, route_id)


async def test_regression_validate_subscription_same_slug_in_two_tenants(gateway: Gateway) -> None:
    acme_route, other_route = await gateway.publish("acme"), await gateway.publish("other")
    subscription_id = await gateway.subscribe(tenant="other")

    assert (await gateway.validate(acme_route)).status_code == 404
    data = (await gateway.validate(other_route)).json()
    assert (data["subscription_id"], data["tenant_id"], data["api_id"]) == (subscription_id, "other", other_route)


async def test_regression_validate_subscription_refuses_foreign_row_holding_the_uuid(gateway: Gateway) -> None:
    route_id = await gateway.publish("acme")
    # A tenant chooses the api_id of its own subscriptions and the slug of its own APIs.
    await gateway.publish("other", slug=route_id)
    await gateway.subscribe(api_id=route_id, tenant="other")

    assert (await gateway.validate(route_id)).status_code == 404


@pytest.mark.parametrize("deleted", [False, True])
async def test_regression_validate_subscription_rejects_shared_id(gateway: Gateway, deleted: bool) -> None:
    shared_id = await gateway.publish(deleted=deleted)
    other_route = await gateway.publish(slug=shared_id)
    await gateway.subscribe(api_id=shared_id)

    # The stored value could refer to either API, even after a soft delete.
    assert (await gateway.validate(shared_id)).status_code == 404
    assert (await gateway.validate(other_route)).status_code == 404


async def test_regression_validate_subscription_rejects_ambiguous_route_even_for_unique_slug(gateway: Gateway) -> None:
    shared_id = await gateway.publish()
    await gateway.publish(slug=shared_id)
    await gateway.subscribe(api_id=SLUG)

    assert (await gateway.validate(shared_id)).status_code == 404


async def test_regression_validate_subscription_checks_the_original_uuid_spelling(gateway: Gateway) -> None:
    route_id = await gateway.publish()
    slug = route_id.replace("-", "")
    other_route = await gateway.publish(slug=slug)
    await gateway.subscribe(api_id=route_id)
    await gateway.subscribe(api_id=slug)

    assert (await gateway.validate(slug)).status_code == 404
    assert (await gateway.validate(other_route)).status_code == 404


async def test_regression_validate_subscription_keeps_unique_uuid_when_slug_is_ambiguous(gateway: Gateway) -> None:
    shared_id = await gateway.publish()
    other_route = await gateway.publish(slug=shared_id)
    subscription_id = await gateway.subscribe(api_id=other_route, expires_at=NOW + timedelta(days=1))
    await gateway.subscribe(api_id=shared_id)

    response = await gateway.validate(other_route)

    assert response.status_code == 200, response.text
    assert response.json()["subscription_id"] == subscription_id


async def test_regression_validate_subscription_ignores_slug_collision_in_another_tenant(gateway: Gateway) -> None:
    route_id = await gateway.publish()
    await gateway.publish("other", slug=route_id)
    subscription_id = await gateway.subscribe(api_id=route_id)

    response = await gateway.validate(route_id)

    assert response.status_code == 200, response.text
    assert response.json()["subscription_id"] == subscription_id


@pytest.mark.parametrize("stored_as_uuid", [False, True])
async def test_regression_validate_subscription_ignores_deleted_entry(gateway: Gateway, stored_as_uuid: bool) -> None:
    deleted_route = await gateway.publish(deleted=True)
    await gateway.subscribe(api_id=deleted_route if stored_as_uuid else SLUG)

    assert (await gateway.validate(deleted_route)).status_code == 404


async def test_regression_validate_subscription_uses_the_live_entry_of_a_recreated_api(gateway: Gateway) -> None:
    deleted_route, live_route = await gateway.publish(deleted=True), await gateway.publish()
    await gateway.subscribe()

    assert (await gateway.validate(deleted_route)).status_code == 404
    assert (await gateway.validate(live_route)).json()["api_id"] == live_route


@pytest.mark.parametrize("slug", [SLUG, "3f0f6f0e-6f0c-4a52-9c39-0f3f5b7f1a11"])
async def test_regression_validate_subscription_still_accepts_the_slug(gateway: Gateway, slug: str) -> None:
    await gateway.publish(slug=slug)
    subscription_id = await gateway.subscribe(api_id=slug)

    response = await gateway.validate(slug)

    assert response.status_code == 200, response.text
    assert (response.json()["subscription_id"], response.json()["api_id"]) == (subscription_id, slug)


@pytest.mark.parametrize("live_deadline", [None, NOW + timedelta(days=1)])
async def test_regression_validate_subscription_prefers_the_unexpired_row(
    gateway: Gateway, live_deadline: datetime | None
) -> None:
    route_id = await gateway.publish()
    live = await gateway.subscribe(api_id=route_id, expires_at=live_deadline)
    await gateway.subscribe(expires_at=NOW - timedelta(days=1))

    response = await gateway.validate(route_id)

    assert response.status_code == 200, response.text
    assert response.json()["subscription_id"] == live


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"status": SubscriptionStatus.PENDING}, 404),
        ({"status": SubscriptionStatus.SUSPENDED}, 404),
        ({"status": SubscriptionStatus.REVOKED}, 404),
        ({"oauth_client_id": "another-client"}, 404),
        ({"expires_at": NOW - timedelta(days=1)}, 403),
    ],
)
async def test_regression_validate_subscription_by_uuid_keeps_refusals(
    gateway: Gateway, fields: dict[str, Any], expected: int
) -> None:
    route_id = await gateway.publish()
    await gateway.subscribe(**fields)

    assert (await gateway.validate(route_id)).status_code == expected
