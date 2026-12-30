# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Error snapshots hold request and response bodies: only their tenant reads them."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from src.auth import dependencies
from src.auth.dependencies import User, get_current_user
from src.features.error_snapshots.config import SnapshotSettings
from src.features.error_snapshots.middleware import ErrorSnapshotMiddleware, SimpleErrorSnapshotMiddleware
from src.features.error_snapshots.router import get_snapshot_service, router
from src.features.error_snapshots.service import SnapshotService
from src.features.error_snapshots.storage import SnapshotStorage
from src.tenant_id import UNATTRIBUTED_TENANT_ID

SNAPSHOT = "/v1/snapshots/SNP-20260115-094512-a1b2c3d4"
READS = [
    ("GET", "/v1/snapshots"),
    ("GET", "/v1/snapshots/stats"),
    ("GET", "/v1/snapshots/stats/summary"),
    ("GET", "/v1/snapshots/filters"),
    ("GET", SNAPSHOT),
    ("PATCH", SNAPSHOT),
    ("DELETE", SNAPSHOT),
    ("POST", f"{SNAPSHOT}/replay"),
]
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PRIVATE = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
PUBLIC = (
    KEY.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
)


def _headers(role: str = "viewer", **claims) -> dict[str, str]:
    now = datetime.now(UTC)
    payload = {
        "sub": "u1",
        "email": "u1@example.invalid",
        "preferred_username": "u1",
        "realm_access": {"roles": [role]},
        "aud": "control-plane-api",
        "iss": "https://auth.example.invalid/realms/stoa",
        "iat": now,
        "exp": now + timedelta(minutes=5),
        **claims,
    }
    return {"Authorization": f"Bearer {jwt.encode(payload, PRIVATE, algorithm='RS256')}"}


@pytest.fixture
def storage() -> MagicMock:
    storage = MagicMock(spec=SnapshotStorage)
    storage.save = AsyncMock(return_value="stored")
    storage.get = AsyncMock(return_value=None)
    storage.list = AsyncMock(return_value=([], 0))
    storage.delete = AsyncMock(return_value=False)
    return storage


@pytest.fixture(params=[ErrorSnapshotMiddleware, SimpleErrorSnapshotMiddleware])
async def client(request, monkeypatch, storage) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(dependencies.settings, "KEYCLOAK_URL", "https://auth.example.invalid")
    monkeypatch.setattr(dependencies.settings, "KEYCLOAK_REALM", "stoa")
    monkeypatch.setattr(dependencies.settings, "KEYCLOAK_CLIENT_ID", "control-plane-api")
    monkeypatch.setattr(dependencies.settings, "STOA_DISABLE_AUTH", False)
    monkeypatch.setattr(dependencies, "get_keycloak_public_key", AsyncMock(return_value=PUBLIC))
    service = SnapshotService(storage=storage, settings=SnapshotSettings(async_capture=False))
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_snapshot_service] = lambda: service

    @app.get("/broken")
    async def broken(user: User = Depends(get_current_user)):
        raise RuntimeError("private detail")

    @app.get("/anonymous")
    async def anonymous():
        raise RuntimeError("private detail")

    app.add_middleware(request.param, service=service)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def _owner(client: AsyncClient, storage: MagicMock, path: str, headers: dict[str, str]) -> str:
    assert (await client.get(path, headers=headers)).status_code == 500
    storage.save.assert_awaited_once()
    return storage.save.await_args.args[0].tenant_id


async def test_regression_snapshot_belongs_to_the_authenticated_tenant(client, storage):
    headers = {**_headers(tenant_id="acme"), "X-Tenant-ID": "other"}
    assert await _owner(client, storage, "/broken", headers) == "acme"


@pytest.mark.parametrize("path", ["/broken", "/anonymous"])
async def test_regression_snapshot_ignores_an_unverified_tenant(client, storage, path):
    headers = {**(_headers() if path == "/broken" else {}), "X-Tenant-ID": "other"}
    assert await _owner(client, storage, path, headers) == UNATTRIBUTED_TENANT_ID


def _tenants_read(storage: MagicMock) -> set[str]:
    calls = [*storage.list.await_args_list, *storage.get.await_args_list, *storage.delete.await_args_list]
    return {call.kwargs.get("tenant_id") or next(a for a in call.args if not a.startswith("SNP-")) for call in calls}


@pytest.mark.parametrize(("method", "path"), READS)
async def test_regression_snapshot_reader_stays_in_their_tenant(client, storage, method, path):
    body = {"resolution_status": "resolved"} if method == "PATCH" else None
    answer = await client.request(method, path, headers=_headers(tenant_id="acme"), json=body)
    assert answer.status_code in (200, 404)
    assert _tenants_read(storage) == {"acme"}


@pytest.mark.parametrize(("method", "path"), READS)
async def test_regression_snapshot_refuses_a_reader_without_tenant(client, storage, method, path):
    body = {"resolution_status": "resolved"} if method == "PATCH" else None
    answer = await client.request(method, path, headers=_headers("tenant-admin"), json=body)
    assert answer.status_code == 403
    assert _tenants_read(storage) == set()


@pytest.mark.parametrize(("method", "path"), READS)
async def test_regression_snapshot_admin_reads_unattributed_ones(client, storage, method, path):
    body = {"resolution_status": "resolved"} if method == "PATCH" else None
    answer = await client.request(method, path, headers=_headers("cpi-admin"), json=body)
    assert answer.status_code in (200, 404)
    assert _tenants_read(storage) == {UNATTRIBUTED_TENANT_ID}
