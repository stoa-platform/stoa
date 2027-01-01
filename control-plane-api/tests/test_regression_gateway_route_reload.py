"""Gateway route snapshots distinguish unregistered gateways from empty tables."""

from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from src.database import get_db
from src.models.gateway_instance import GatewayInstance, GatewayType
from tests.o1_support import local_session

ROUTES = "/v1/internal/gateways/routes"


@pytest.mark.parametrize("name", ["unregistered", "", "known", "agent"])
async def test_regression_gateway_route_snapshot(
    app: FastAPI,
    async_client: AsyncClient,
    gateway_key_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    async with asynccontextmanager(local_session)("sqlite+aiosqlite:///:memory:") as session:
        session.add(
            GatewayInstance(
                id=uuid4(),
                name="known",
                display_name="Known",
                gateway_type=GatewayType.STOA,
                base_url="http://gateway.test",
                environment="test",
                source="self_register",
                health_details={"hostname": "agent"},
            )
        )
        await session.commit()
        monkeypatch.setitem(app.dependency_overrides, get_db, lambda: session)
        params = {"gateway_name": name}
        assert (await async_client.get(ROUTES, params=params)).status_code == 401
        response = await async_client.get(ROUTES, params=params, headers=gateway_key_headers)
        if name in {"known", "agent"}:
            assert response.status_code == 200
            assert response.json() == []
        else:
            assert response.status_code == 404
            assert response.json() == {"detail": "Gateway instance not found"}
