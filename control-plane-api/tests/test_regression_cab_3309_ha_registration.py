# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""CAB-3309: active Connect replicas must coexist after self-registration."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from src.database import get_db
from src.models.gateway_instance import GatewayInstance, GatewayInstanceStatus
from tests.o1_support import local_session
from tests.test_gateway_internal import REGISTER_URL, STALE_AGE, _registration_payload


@pytest.mark.parametrize(
    ("peer_tenant", "registering_tenant", "replace_stale"),
    [
        ("tenant-b", "tenant-a", False),
        (None, "tenant-a", False),
        ("tenant-a", None, False),
        ("tenant-a", "tenant-a", True),
        (None, None, True),
    ],
)
async def test_regression_cab_3309_only_replaces_stale_replicas_in_same_tenant(
    app: FastAPI,
    async_client: AsyncClient,
    gateway_key_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    peer_tenant: str | None,
    registering_tenant: str | None,
    replace_stale: bool,
) -> None:
    async def register(hostname: str, tenant_id: str | None) -> UUID:
        payload = _registration_payload(hostname=hostname, mode="connect", deployment_id="blue", tenant_id=tenant_id)
        response = await async_client.post(REGISTER_URL, json=payload, headers=gateway_key_headers)
        assert response.status_code == 201, response.text
        return UUID(response.json()["id"])

    async with asynccontextmanager(local_session)() as db:
        monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
        stale_id = await register("envoy-connect-0", peer_tenant)
        active_id = await register("envoy-connect-1", peer_tenant)
        stale = await db.get(GatewayInstance, stale_id, populate_existing=True)
        assert stale is not None
        assert stale.deleted_at is None
        stale.last_health_check = datetime.now(UTC) - timedelta(seconds=STALE_AGE)
        await db.commit()

        new_id = await register("envoy-connect-2", registering_tenant)
        assert len({stale_id, active_id, new_id}) == 3
        await db.refresh(stale)
        assert stale.tenant_id == peer_tenant
        assert (stale.deleted_at is not None) is replace_stale
        for instance_id, tenant_id in ((active_id, peer_tenant), (new_id, registering_tenant)):
            instance = await db.get(GatewayInstance, instance_id, populate_existing=True)
            assert instance is not None
            assert instance.tenant_id == tenant_id
            assert instance.deleted_at is None
            assert instance.status == GatewayInstanceStatus.ONLINE
            assert instance.health_details["deployment_id"] == "blue"


@pytest.mark.parametrize(
    ("argocd_tenant", "registering_tenant", "adopt"),
    [
        ("tenant-b", "tenant-a", False),
        ("tenant-a", None, False),
        (None, "tenant-a", False),
        ("tenant-a", "tenant-a", True),
        (None, None, True),
    ],
)
async def test_regression_cab_3309_adopts_argocd_only_in_same_tenant(
    app: FastAPI,
    async_client: AsyncClient,
    gateway_key_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    argocd_tenant: str | None,
    registering_tenant: str | None,
    adopt: bool,
) -> None:
    async with asynccontextmanager(local_session)() as db:
        monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
        payload = _registration_payload(mode="connect", deployment_id="blue", tenant_id=registering_tenant)
        response = await async_client.post(REGISTER_URL, json=payload, headers=gateway_key_headers)
        assert response.status_code == 201, response.text
        stale = await db.get(GatewayInstance, UUID(response.json()["id"]))
        assert stale is not None
        stale.last_health_check = datetime.now(UTC) - timedelta(seconds=STALE_AGE)
        argocd = GatewayInstance(
            name="argocd-connect",
            display_name="ArgoCD Connect",
            source="argocd",
            tenant_id=argocd_tenant,
            gateway_type=stale.gateway_type,
            environment=stale.environment,
            base_url="https://argocd.example.com",
            version="0.0.1",
            capabilities=["rest"],
            status=GatewayInstanceStatus.OFFLINE,
        )
        db.add(argocd)
        await db.commit()
        argocd_row = select(GatewayInstance.__table__).where(GatewayInstance.id == argocd.id)
        before = (await db.execute(argocd_row)).one()

        payload["hostname"] = "envoy-connect-new"
        response = await async_client.post(REGISTER_URL, json=payload, headers=gateway_key_headers)
        assert response.status_code == 201, response.text
        registered = await db.get(GatewayInstance, UUID(response.json()["id"]), populate_existing=True)
        assert registered is not None
        if adopt:
            assert registered.id == argocd.id
            assert registered.source == "argocd"
        else:
            assert (await db.execute(argocd_row)).one() == before
            assert registered.id not in (argocd.id, stale.id)
            assert registered.source == "self_register"
        assert registered.tenant_id == registering_tenant
        assert registered.version == payload["version"]
        assert registered.capabilities == payload["capabilities"]
        assert registered.status == GatewayInstanceStatus.ONLINE
        assert registered.base_url == payload["admin_url"]
        await db.refresh(stale)
        assert stale.deleted_at is not None
