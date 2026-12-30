# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Error snapshots hold request and response bodies: only their tenant reads them."""

import asyncio
import json
import time
import tracemalloc
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from httpx import ASGITransport, AsyncClient

from src.auth import dependencies
from src.auth.dependencies import User, get_current_user
from src.features.error_snapshots.config import SnapshotSettings
from src.features.error_snapshots.masking import PIIMasker
from src.features.error_snapshots.middleware import ErrorSnapshotMiddleware, SimpleErrorSnapshotMiddleware
from src.features.error_snapshots.models import ErrorSnapshot, RequestSnapshot, ResponseSnapshot, SnapshotTrigger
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

    for path in (
        "/v1/tenants/acme/chat",
        "/v1/tenants/acme/chat/conversations",
        "/api/v1/tenants/acme/chat/conversations",
        "/v1/tenants/chat/apis",
    ):
        app.add_api_route(path, unavailable, methods=["POST"])

    @app.post("/sync")
    async def sync(tasks: BackgroundTasks, user: User = Depends(get_current_user)):
        def fail():
            raise RuntimeError(f"private detail {CANARY}")

        tasks.add_task(fail)
        return {"status": "started"}

    @app.get("/slow")
    async def slow(user: User = Depends(get_current_user)):
        await asyncio.sleep(0.25)
        return {"id": "k1", "key": CANARY, "key_prefix": "stoa_"}

    @app.get("/anonymous")
    async def anonymous():
        raise RuntimeError("private detail")

    app.add_middleware(request.param, service=service)
    seen: list[dict] = []

    @app.middleware("http")
    async def audit(request: Request, call_next):
        """Read the identity after the call, as the audit middleware does."""
        response = await call_next(request)
        seen.append(getattr(request.state, "user", {}))
        return response

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        http.seen = seen
        http.variant = request.param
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
    snapshot = storage.save.await_args.args[0]
    assert snapshot.response.body == "RuntimeError", "the API hides the text of a failure, so must the snapshot"
    assert "private detail" not in snapshot.model_dump_json()


@pytest.mark.parametrize("path", ["/broken", "/anonymous"])
async def test_regression_snapshot_ignores_an_unverified_tenant(client, storage, path):
    headers = {**(_headers() if path == "/broken" else {}), "X-Tenant-ID": "other"}
    assert await _owner(client, storage, path, headers) == UNATTRIBUTED_TENANT_ID


def _tenants_read(storage: MagicMock) -> set[str]:
    calls = [*storage.list.await_args_list, *storage.get.await_args_list, *storage.delete.await_args_list]
    return {call.kwargs.get("tenant_id") or next(a for a in call.args if not a.startswith("SNP-")) for call in calls}


@pytest.mark.parametrize(("method", "path"), READS)
@pytest.mark.parametrize("role", ["viewer", "devops", "tenant-admin"])
async def test_regression_snapshot_reader_stays_in_their_tenant(client, storage, method, path, role):
    """Everyone sees the list. Full contents, changes and replays are for administrators."""
    body = {"resolution_status": "resolved"} if method == "PATCH" else None
    answer = await client.request(
        method, path, headers={**_headers(role, tenant_id="acme"), "X-Tenant-ID": "other"}, json=body
    )
    if SNAPSHOT in path and role != "tenant-admin":
        assert answer.status_code == 403
        assert _tenants_read(storage) == set()
    else:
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
        ("cpi-admin", None, "", 422, None),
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
        params=None if asked is None else {"tenant_id": asked},
        json={"resolution_status": "resolved"} if method == "PATCH" else None,
    )
    if role == "cpi-admin" and read == "beta" and method in ("PATCH", "DELETE"):
        status, read = 403, None  # Only a tenant changes its own snapshots.
    assert answer.status_code == status if status else answer.status_code in (200, 404)
    if role == "cpi-admin":
        assert [user["tenant_id"] for user in client.seen] == [None], "audited as the platform, even when refused"
    if status == 422:
        assert answer.json()["detail"][0]["loc"] == ["query", "tenant_id"]
    assert _tenants_read(storage) == ({read} if read else set())


@pytest.mark.parametrize(
    ("role", "own", "owner"), [("tenant-admin", "acme", "acme"), ("cpi-admin", "beta", UNATTRIBUTED_TENANT_ID)]
)
async def test_regression_snapshot_changes_keep_their_owner(client, storage, role, own, owner):
    """The snapshot stays where it was, and the audit trail does not blame the administrator's tenant."""
    kept = ErrorSnapshot(
        tenant_id=owner,
        trigger=SnapshotTrigger.ERROR_5XX,
        request=RequestSnapshot(method="POST", path="/orders"),
        response=ResponseSnapshot(status=503, duration_ms=5),
    )
    storage.get.return_value = kept
    storage.delete.return_value = True
    call = {"headers": _headers(role, tenant_id=own)}
    answer = await client.patch(SNAPSHOT, json={"resolution_status": "resolved"}, **call)
    assert answer.status_code == 200
    saved = storage.save.await_args.args[0]
    assert (saved.tenant_id, saved.resolution_status.value) == (owner, "resolved")
    assert "/orders" in (await client.post(f"{SNAPSHOT}/replay", **call)).text
    assert (await client.delete(SNAPSHOT, **call)).status_code == 204
    assert {user["tenant_id"] for user in client.seen} == {"acme" if role == "tenant-admin" else None}
    assert {user["sub"] for user in client.seen} == {"u1"}
    assert _tenants_read(storage) == {owner}


async def test_regression_snapshot_without_contents_cannot_be_replayed(client, storage):
    """Replaying a purge without its retention parameter would delete more than asked."""
    path = "/v1/tenants/acme/chat/conversations"
    call = {"headers": _headers("tenant-admin", tenant_id="acme")}
    assert (await client.post(path, params={"retention_days": "365"}, **call)).status_code == 503
    storage.get.return_value = await _saved(storage)
    answer = await client.post(f"{SNAPSHOT}/replay", **call)
    assert answer.status_code == 409
    assert "curl" not in answer.text


async def test_regression_snapshot_from_the_gateway_without_headers_can_be_replayed(client, storage):
    storage.get.return_value = ErrorSnapshot(
        tenant_id="acme",
        trigger=SnapshotTrigger.ERROR_5XX,
        request=RequestSnapshot(method="GET", path="/orders", query_params={"page": "2"}),
        response=ResponseSnapshot(status=503, duration_ms=5),
    )
    answer = await client.post(f"{SNAPSHOT}/replay", headers=_headers("tenant-admin", tenant_id="acme"))
    assert answer.status_code == 200
    assert "page=2" in answer.json()["curl_command"]


@pytest.mark.parametrize(("method", "path"), [("POST", "/unavailable"), ("GET", "/slow")])
@pytest.mark.parametrize(("role", "owner"), [("viewer", "acme"), ("cpi-admin", UNATTRIBUTED_TENANT_ID)])
async def test_regression_snapshot_of_a_plain_response(client, storage, method, path, role, owner):
    """A platform administrator may act on any tenant: their own must not read it."""
    headers = {**_headers(role, tenant_id="acme"), "X-Tenant-ID": "other"}
    answer = await client.request(method, path, headers=headers, json={} if method == "POST" else None)
    assert answer.status_code in (200, 503)
    assert (await _saved(storage)).tenant_id == owner


@pytest.mark.parametrize(
    ("claims", "reason"),
    [
        ({"sub": None, "email": None, "preferred_username": None}, "missing user ID"),
        ({"email": ["not", "text"]}, "malformed_user_claims"),
    ],
)
async def test_regression_snapshot_of_a_rejected_token_has_no_owner(client, storage, claims, reason):
    answer = await client.get("/broken", headers=_headers(tenant_id="acme", **claims))
    assert (answer.status_code, answer.json()["detail"]) == (401, f"Invalid token: {reason}")
    assert client.seen == [{}]
    assert (await _saved(storage)).tenant_id == UNATTRIBUTED_TENANT_ID


async def test_regression_snapshot_never_keeps_a_secret(client, storage):
    secret = CANARY
    names = ["X-Operator-Key", "X-Gateway-Key", "X-Gitlab-Token", "X-Hub-Signature-256", "X-STOA-API-KEY"]
    body = {
        "name": "billing",
        "credentials": {"scheme": secret},
        "auth_config": {"header_name": "X-Backend", "header_value": secret},
        "settings": [{"name": "prod", "key": "client_secret", "value": secret}, {"Label": "otp", "Value": secret}],
        "auth": {
            "bearer_token": secret,
            "storage_secret_key": secret,
            "tokens": [secret],
            "clientSecret": secret,
            "credential_value": secret,
            "new_api_key": secret,
        },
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
    "path",
    [
        "/v1/tenants/acme/chat/conversations",
        "/api/v1/tenants/acme/chat/conversations",
        "/v1/tenants/acme/chat",
        "/slow",
    ],
)
async def test_regression_snapshot_leaves_out_private_contents(client, storage, path):
    """A tenant administrator must not read a colleague's conversation or a platform answer."""
    note = "between us"
    answer = await client.request(
        "GET" if path == "/slow" else "POST",
        path,
        headers={
            **_headers(tenant_id="acme"),
            **dict.fromkeys(("Referer", "User-Agent", "X-Forwarded-For", "X-Trace-Id", "X-Request-Id"), note),
        },
        params={"q": note},
        json={"content": note},
    )
    assert answer.status_code == (200 if path == "/slow" else 503)
    snapshot = await _saved(storage)
    assert (snapshot.request.body, snapshot.response.body) == (None, None)
    assert (snapshot.request.path, snapshot.response.status) == (path, answer.status_code)
    assert (snapshot.request.headers, snapshot.request.query_params, snapshot.response.headers) == ({}, {}, {})
    assert (snapshot.request.client_ip, snapshot.request.user_agent, snapshot.trace_id) == (None, None, None)
    assert note not in snapshot.model_dump_json()


async def test_regression_snapshot_of_a_failed_background_task_hides_its_text(client, storage):
    """The caller got a success. What failed next is not theirs to read, nor is the request an error."""
    answer = await client.post("/sync", headers=_headers(tenant_id="acme"), json={"content": "between us"})
    assert answer.status_code == 200
    if client.variant is SimpleErrorSnapshotMiddleware:
        await asyncio.sleep(0.1)
        storage.save.assert_not_called()  # This variant only sees the response.
        return
    snapshot = await _saved(storage)
    assert snapshot.response.status == 200
    assert (snapshot.request.body, snapshot.response.body, snapshot.request.headers) == (None, None, {})
    assert "private detail" not in snapshot.model_dump_json()


async def test_regression_snapshot_never_keeps_a_new_key(client, storage):
    """A slow but successful creation returns the key it has just made."""
    assert (await client.get("/slow", headers=_headers(tenant_id="acme"))).json()["key"] == CANARY
    snapshot = await _saved(storage)
    assert CANARY not in snapshot.model_dump_json()


@pytest.mark.parametrize(
    "text",
    [
        f"grant_type=x&client_secret={CANARY}",
        f"clientSecret={CANARY}",
        f"credentials%5Bpassword%5D={CANARY}&page=2",
        f"pass%77ord={CANARY}",
        f"cvv={CANARY}",
        f"--b\r\nContent-Disposition: form-data; name = 'access_key'\r\n\r\n{CANARY}\r\n--b--",
        f'--b\r\nContent-Disposition: form-data; name="access_key"\r\n\r\n{CANARY}\r\n--b--',
        "broken " + json.dumps({"api_key": CANARY})[:-1],
        json.dumps(json.dumps({"api_key": CANARY})),
        f"refresh_token={CANARY}",
    ],
)
def test_regression_snapshot_masks_raw_text(text):
    assert CANARY not in json.dumps(PIIMasker().mask_body(text)[0])


@pytest.mark.parametrize(
    ("form", "kept"),
    [
        (f"tag=a&tag=b&signing_key={CANARY}&page=2", "tag=a&tag=b&signing_key=[REDACTED]&page=2"),
        (f"page=2&credentials%5Bpassword%5D={CANARY}", "page=2&credentials%5Bpassword%5D=[REDACTED]"),
        ("tag=a&tag=b&page=2&note=caf%C3%A9", "tag=a&tag=b&page=2&note=caf%C3%A9"),
        ("label=caf%E9&otp=1", "label=caf%E9&otp=[REDACTED]"),
        ("memo=4111111111111111%5Fref&page=2", "[REDACTED]"),
        ("mail=jane%40example.com&page=2", "mail=[REDACTED]&page=2"),
        (f"next=https%3A%2F%2Fa.example%2Fcb%3Faccess_token%3D{CANARY}&page=2", "next=[REDACTED]&page=2"),
    ],
)
def test_regression_snapshot_masks_forms_in_place(form, kept):
    """A replay needs the same fields, in the same order and format."""
    assert PIIMasker().mask_body(form)[0] == kept


@pytest.mark.parametrize("text", ["a=" * 1000 + "x", "a=" + "a%3D" * 1000 + "x", "a=" * 1000 + f"password={CANARY}"])
def test_regression_snapshot_masks_nested_forms_without_recursing_forever(text):
    """An error here would lose the whole snapshot."""
    assert CANARY not in json.dumps(PIIMasker().mask_body({"steps": [{"error": text}]})[0])


def test_regression_snapshot_keeps_counters_in_forms():
    form = "total_tokens=1000000000&tokens_delta=-1&cost_per_input_token=0.5&page=2"
    assert PIIMasker().mask_body(form) == (form, [])
    assert PIIMasker().mask_query_params({"total_tokens": "12"}) == ({"total_tokens": "12"}, [])
    assert PIIMasker().mask_query_params({"signing_key": "12"})[0] == {"signing_key": "[REDACTED]"}
    assert PIIMasker().mask_body({"cost_per_input_token": "1e-6", "cost_per_output_token": "1e+2"})[1] == []


async def test_regression_snapshot_keeps_the_errors_of_a_tenant_named_chat(client, storage):
    answer = await client.post("/v1/tenants/chat/apis", headers=_headers(tenant_id="chat"), json={"name": "billing"})
    assert answer.status_code == 503
    assert (await _saved(storage)).request.body == {"name": "billing"}


def test_regression_snapshot_bounds_paths_while_masking():
    form = "&".join(f"key{i}=x" for i in range(3000))
    tracemalloc.start()
    PIIMasker().mask_body({"p" * 32_000: form})
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 10_000_000


def test_regression_snapshot_keeps_counters_in_headers():
    headers = {"X-RateLimit-Remaining-Tokens": "42", "X-Page": "2"}
    assert PIIMasker().mask_headers(headers) == (headers, [])
    assert PIIMasker().mask_headers({"X-Backend-Token": "42"})[0] == {"X-Backend-Token": "[REDACTED]"}


@pytest.mark.parametrize(("fails_at", "status"), [("http.response.start", 500), (None, 200)])
async def test_regression_snapshot_counts_a_response_only_once_sent(storage, fails_at, status):
    """A header outside UTF-8 is legal, and a response that never left was not a success."""

    async def app(scope, receive, send):
        scope["state"] = {"user": {"tenant_id": "acme", "roles": []}}
        await send({"type": "http.response.start", "status": 200, "headers": [(b"x-name", "é".encode("latin-1"))]})
        raise RuntimeError("late failure")

    async def send(message):
        if message["type"] == fails_at:
            raise OSError("connection lost")

    service = SnapshotService(storage=storage, settings=SnapshotSettings())
    scope = {"type": "http", "method": "GET", "path": "/x", "headers": [], "query_string": b""}
    with pytest.raises((OSError, RuntimeError)):
        await ErrorSnapshotMiddleware(app, service)(scope, AsyncMock(), send)
    assert (await _saved(storage)).response.status == status


def test_regression_snapshot_masks_a_secret_inside_a_parameter():
    params = {"next": f"https://a.example/cb?access_token={CANARY}", "page": "2"}
    assert PIIMasker().mask_query_params(params)[0] == {"next": "[REDACTED]", "page": "2"}
    assert PIIMasker().mask_body("signing_key=1234")[0] == "signing_key=[REDACTED]"


@pytest.mark.parametrize("text", ["a." * 50_000, "x=" * 20 + "a." * 50_000, "a" * 100_000])
def test_regression_snapshot_masks_large_text_quickly(text):
    """Masking runs on the event loop. A quadratic search would take minutes here."""
    start = time.perf_counter()
    PIIMasker().mask_body(text)
    assert time.perf_counter() - start < 10


def test_regression_snapshot_masks_what_is_too_deep():
    body: dict = {"password": CANARY}
    for _ in range(25):
        body = {"level": body}
    assert CANARY not in json.dumps(PIIMasker().mask_body(body)[0])


@pytest.mark.parametrize("value", ["key=x&" * 1000 + "a=1", [{"pin": 1}] * 900])
def test_regression_snapshot_bounds_the_list_of_masked_fields(value):
    _, body, _, paths = PIIMasker().mask_snapshot_data({}, {"long_parent_name" * 300: value})
    assert "[REDACTED]" in json.dumps(body)
    assert 0 < len(json.dumps(paths)) < 60_000


def test_regression_snapshot_reports_a_deep_list_once():
    body: dict | list = [7] * 2000
    for _ in range(20):
        body = {"long_parent_name" * 10: body}
    masked, paths = PIIMasker().mask_body(body)
    assert len(paths) == 1
    assert "[REDACTED]" in json.dumps(masked)


@pytest.mark.parametrize(
    ("name", "secret"),
    [
        *(
            (n, True)
            for n in ("key", "secret_key", "accessKey", "apikey", "APIToken", "X-STOAKey", "api_key_hash", "apiKey2")
        ),
        *((n, True) for n in ("X-Token-Value", "X-Auth-Token-V2", "X-Hub-Signature-256", "Set-Cookie", "header_value")),
        *(
            (n, False)
            for n in (
                "token_url",
                "tokenType",
                "api_key_prefix",
                "credential_ref",
                "secret_name",
                "key_id",
                "key_size",
                "Idempotency-Key",
            )
        ),
        *((n, False) for n in ("status", "detail", "author", "X-Request-Id", "Content-Type", "tenant_id", "")),
    ],
)
def test_regression_snapshot_recognises_secret_names(name, secret):
    assert PIIMasker().is_secret_name(name) is secret


def test_regression_snapshot_masks_numbers_but_not_counters():
    counters = {
        "total_tokens": 12,
        "user_tokens_today": 3,
        "tokens_delta": -1,
        "cost_per_input_token": 0.5,
        "total_secrets": 4,
        "has_credentials": True,
        "status": 503,
    }
    masked, paths = PIIMasker().mask_body({"signing_key": 7, **counters})
    assert masked == {"signing_key": "[REDACTED]", **counters}
    assert paths == ["body.signing_key"]


def test_regression_snapshot_keeps_useful_fields():
    body = {
        "detail": "Invalid token: missing user ID",
        "token_url": "https://idp.example.com/oauth",
        "settings": [{"name": "region", "value": "eu"}],
        "status": "failed",
    }
    assert PIIMasker().mask_body(body) == (body, [])
