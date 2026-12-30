# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Error snapshots hold request and response bodies: only their tenant reads them."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI, HTTPException, Request
from httpx import ASGITransport, AsyncClient

from src.auth import dependencies
from src.auth.dependencies import User, get_current_user
from src.features.error_snapshots.config import SnapshotSettings
from src.features.error_snapshots.masking import PIIMasker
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
CANARY = "Canary-7"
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
    payload = {name: value for name, value in payload.items() if value is not None}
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
    settings = SnapshotSettings(capture_on_4xx=True, timeout_threshold_ms=200)
    assert settings.async_capture, "test the production default"
    service = SnapshotService(storage=storage, settings=settings)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_snapshot_service] = lambda: service

    @app.get("/broken")
    async def broken(user: User = Depends(get_current_user)):
        raise RuntimeError("private detail")

    @app.post("/unavailable")
    async def unavailable(request: Request, user: User = Depends(get_current_user)):
        await request.body()
        raise HTTPException(status_code=503, detail=f"unavailable for {user.username}")

    @app.get("/slow")
    async def slow(user: User = Depends(get_current_user)):
        await asyncio.sleep(0.25)
        return {"private": "result"}

    @app.get("/anonymous")
    async def anonymous():
        raise RuntimeError("private detail")

    app.add_middleware(request.param, service=service)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def _saved(storage: MagicMock):
    """Return the only snapshot, once the background capture has run."""
    for _ in range(100):
        if storage.save.await_count:
            break
        await asyncio.sleep(0.01)
    storage.save.assert_awaited_once()
    return storage.save.await_args.args[0]


async def _owner(client: AsyncClient, storage: MagicMock, path: str, headers: dict[str, str]) -> str:
    assert (await client.get(path, headers=headers)).status_code == 500
    return (await _saved(storage)).tenant_id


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
@pytest.mark.parametrize(
    ("role", "own", "asked", "status", "read"),
    [
        ("cpi-admin", None, None, 0, UNATTRIBUTED_TENANT_ID),
        ("cpi-admin", "acme", None, 0, UNATTRIBUTED_TENANT_ID),
        ("cpi-admin", None, "beta", 0, "beta"),
        ("cpi-admin", None, "../beta", 422, None),
        ("tenant-admin", "acme", "acme", 0, "acme"),
        ("tenant-admin", "acme", "beta", 403, None),
        ("tenant-admin", "acme", UNATTRIBUTED_TENANT_ID, 403, None),
        ("tenant-admin", None, "beta", 403, None),
    ],
)
async def test_regression_snapshot_only_platform_admins_choose_a_tenant(
    client, storage, method, path, role, own, asked, status, read
):
    headers = _headers(role, **({"tenant_id": own} if own else {}))
    answer = await client.request(
        method,
        path,
        headers=headers,
        params={"tenant_id": asked} if asked else None,
        json={"resolution_status": "resolved"} if method == "PATCH" else None,
    )
    assert answer.status_code == status if status else answer.status_code in (200, 404)
    assert _tenants_read(storage) == ({read} if read else set())


@pytest.mark.parametrize(("method", "path"), [("POST", "/unavailable"), ("GET", "/slow")])
@pytest.mark.parametrize(("role", "owner"), [("viewer", "acme"), ("cpi-admin", UNATTRIBUTED_TENANT_ID)])
async def test_regression_snapshot_of_a_plain_response(client, storage, method, path, role, owner):
    """A platform administrator may act on any tenant: their own must not read it."""
    headers = {**_headers(role, tenant_id="acme"), "X-Tenant-ID": "other"}
    answer = await client.request(method, path, headers=headers, json={} if method == "POST" else None)
    assert answer.status_code in (200, 503)
    assert (await _saved(storage)).tenant_id == owner


async def test_regression_snapshot_of_a_rejected_token_has_no_owner(client, storage):
    headers = _headers(tenant_id="acme", sub=None, email=None, preferred_username=None)
    answer = await client.get("/broken", headers=headers)
    assert (answer.status_code, answer.json()["detail"]) == (401, "Invalid token: missing user ID")
    assert (await _saved(storage)).tenant_id == UNATTRIBUTED_TENANT_ID


async def test_regression_snapshot_never_keeps_a_secret(client, storage):
    secret = CANARY
    names = ["X-Operator-Key", "X-Gateway-Key", "X-Gitlab-Token", "X-Hub-Signature-256", "X-STOA-API-KEY"]
    body = {
        "name": "billing",
        "credentials": {"scheme": secret},
        "auth": {"bearer_token": secret, "clientSecret": secret, "credential_value": secret, "new_api_key": secret},
    }
    params = {"access_token": secret, "api-key": secret, "page": "2"}
    headers = {**_headers(tenant_id="acme"), **dict.fromkeys(names[1:], secret)}
    assert (await client.post("/unavailable", headers=headers, params=params, json=body)).status_code == 503
    snapshot = await _saved(storage)
    assert secret not in snapshot.model_dump_json()
    assert snapshot.request.body["name"] == "billing"
    assert snapshot.request.query_params["page"] == "2"
    masked, _ = PIIMasker().mask_headers(dict.fromkeys(names, secret))
    assert secret not in masked.values()


@pytest.mark.parametrize(
    "text",
    [
        f"grant_type=x&client_secret={CANARY}",
        "broken " + json.dumps({"api_key": CANARY})[:-1],
        f"refresh_token={CANARY}",
    ],
)
def test_regression_snapshot_masks_raw_text(text):
    assert CANARY not in json.dumps(PIIMasker().mask_body(text)[0])


def test_regression_snapshot_masks_what_is_too_deep():
    body: dict = {"password": CANARY}
    for _ in range(25):
        body = {"level": body}
    assert CANARY not in json.dumps(PIIMasker().mask_body(body)[0])


def test_regression_snapshot_keeps_useful_fields():
    body = {
        "detail": "Invalid token: missing user ID",
        "total_tokens": 12,
        "has_credentials": True,
        "token_url": "https://idp.example.com/token",
        "api_key_prefix": "stoa_sk_",
        "status": "failed",
    }
    assert PIIMasker().mask_body(body) == (body, [])
