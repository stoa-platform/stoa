# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""CAB-3309: active Connect replicas must coexist after self-registration."""

from contextlib import asynccontextmanager
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from src.database import get_db
from src.models.gateway_instance import GatewayInstance, GatewayInstanceStatus
from tests.o1_support import local_session
from tests.test_gateway_internal import REGISTER_URL, _registration_payload


async def test_regression_cab_3309_second_replica_does_not_soft_delete_first(
    app: FastAPI, async_client: AsyncClient, gateway_key_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def register(hostname: str) -> UUID:
        payload = _registration_payload(hostname=hostname, mode="connect", deployment_id="blue")
        response = await async_client.post(REGISTER_URL, json=payload, headers=gateway_key_headers)
        assert response.status_code == 201, response.text
        return UUID(response.json()["id"])

    async with asynccontextmanager(local_session)() as db:
        monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
        first_id = await register("envoy-connect-0")
        second_id = await register("envoy-connect-1")

        assert first_id != second_id
        for instance_id in (first_id, second_id):
            instance = await db.get(GatewayInstance, instance_id, populate_existing=True)
            assert instance is not None
            assert instance.deleted_at is None
            assert instance.status == GatewayInstanceStatus.ONLINE
            assert instance.health_details["deployment_id"] == "blue"
