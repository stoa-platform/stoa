# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from collections.abc import AsyncIterator, Callable
from functools import partial
from logging import DEBUG, ERROR, INFO, WARNING, Logger, LogRecord
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from src.config import SENSITIVE_DEBUG_FLAGS_IN_PROD, settings
from src.routers import subscriptions as sub
from src.services import connector_oauth as oauth
from tests.test_mcp_connectors import _mock_template

Check = Callable[..., LogRecord]
Patch = pytest.MonkeyPatch
BASE = "/v1/subscriptions"
URL = "https://probe-provider.invalid"
CLIENT = "probe-client-identifier"
BODY = {
    "application_id": str(uuid4()),
    "application_name": "probe-app",
    "api_id": "api",
    "api_name": "probe-api",
    "api_version": "1",
    "tenant_id": "acme",
}


@pytest.fixture(params=[False, True], ids=["normal", "diagnostic"])
def check(request: pytest.FixtureRequest, monkeypatch: Patch, caplog: pytest.LogCaptureFixture) -> Check:
    monkeypatch.setattr(settings, "ENVIRONMENT", "dev")
    for flag in SENSITIVE_DEBUG_FLAGS_IN_PROD:
        monkeypatch.setattr(settings, flag, request.param)
    caplog.set_level(WARNING, logger="httpx")
    caplog.set_level(DEBUG, logger=sub.logger.name)
    caplog.set_level(DEBUG, logger=oauth.logger.name)

    def event(logger: Logger, level: int, *parts: object) -> LogRecord:
        assert "probe" not in caplog.text
        for record in caplog.records:
            assert "probe" not in repr((vars(record), record.getMessage()))
            assert not record.exc_info and not record.exc_text
        for record in caplog.records:
            if record.name == logger.name and record.levelno == level and all(str(p) in record.message for p in parts):
                return record
        pytest.fail(f"Missing {logger.name} event {parts} in {caplog.record_tuples}")

    return event


def failure() -> AsyncMock:
    return AsyncMock(side_effect=RuntimeError("probe-detail"))


@pytest.fixture
async def api(
    monkeypatch: Patch, sample_subscription_data: dict, mock_db_session: AsyncMock, mock_user_tenant_admin: sub.User
) -> AsyncIterator[tuple]:
    app = FastAPI()
    app.include_router(sub.router)
    mock_user_tenant_admin.email = "probe-person@example.invalid"
    app.dependency_overrides[sub.get_current_user] = lambda: mock_user_tenant_admin
    app.dependency_overrides[sub.get_db] = lambda: mock_db_session
    sample_subscription_data.update(
        BODY,
        subscriber_email=mock_user_tenant_admin.email,
        expires_at=sample_subscription_data["created_at"],
        ttl_extension_count=0,
        ttl_total_extended_days=0,
        api_key_prefix="probe-old",
    )
    item = sub.Subscription(**sample_subscription_data)
    portal = Mock(tenant_id="acme", owner_id=item.subscriber_id, security_profile=sub.SecurityProfile.API_KEY)
    monkeypatch.setattr(sub.PortalApplicationRepository, "get_by_id", AsyncMock(return_value=portal))
    monkeypatch.setattr(sub.SubscriptionRepository, "create", AsyncMock(return_value=item))
    monkeypatch.setattr(sub.SubscriptionRepository, "get_by_id", AsyncMock(return_value=item))
    monkeypatch.setattr(sub.APIKeyService, "generate_key", lambda: ("probe-new", "probe-hash", "probe-prefix"))
    monkeypatch.setattr(sub.email_service, "send_key_rotation_notification", failure())
    monkeypatch.setattr(sub.kafka_service, "publish", failure())
    for event in ("created", "approved", "revoked", "rejected", "key_rotated", "suspended", "reactivated"):
        hook = AsyncMock() if event in ("suspended", "reactivated") else failure()
        monkeypatch.setattr(sub, f"emit_subscription_{event}", hook)
    for name in ("provision_on_approval", "deprovision_on_revocation"):
        monkeypatch.setattr(sub, name, AsyncMock())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, item, f"{BASE}/{item.id}"


async def test_regression_cab3109_subscription_events(api: tuple, check: Check) -> None:
    client, item, path = api
    info = partial(check, sub.logger, INFO, item.id)
    assert (await client.post(BASE, json=BODY)).status_code == 201
    info("Created subscription", item.subscriber_id)
    info("auto-approved")
    item.status = sub.SubscriptionStatus.PENDING
    assert (await client.post(path + "/approve", json={})).json()["status"] == "active"
    info("approved by", item.subscriber_id)
    assert (await client.post(path + "/rotate-key", json={})).json()["new_api_key"] == "probe-new"
    info("API key rotated", item.subscriber_id, "24h", item.previous_key_expires_at)
    reason = {"reason": "probe-motive", "status_reason": "probe-note"}
    assert (await client.patch(path + "/ttl", json=dict(reason, extend_days=7))).json()["ttl_extension_count"] == 1
    info("TTL extended", "7d", "count=1", "total=7d")
    for action, event in (
        ("suspend", "suspended"),
        ("reactivate", "reactivated"),
        ("revoke", "revoked"),
        ("reject", "rejected"),
    ):
        if action == "reject":
            item.status = sub.SubscriptionStatus.PENDING
        assert (await client.post(f"{path}/{action}", json=reason)).status_code == 200
        assert info(event).getMessage() == f"Subscription {item.id} {event}"
    item.status = sub.SubscriptionStatus.ACTIVE
    assert (await client.delete(path)).status_code == 204
    assert info("cancelled").getMessage() == f"Subscription {item.id} cancelled"
    for operation in ("rotation email", "Kafka", "created", "approved", "key_rotated", "revoked", "rejected"):
        check(sub.logger, WARNING, operation, "RuntimeError")


async def test_regression_cab3109_subscription_errors(api: tuple, check: Check, monkeypatch: Patch) -> None:
    client, item, path = api
    repo = sub.SubscriptionRepository
    repo.create.side_effect = [RuntimeError("probe-create"), item]
    assert (await client.post(BASE, json=BODY)).status_code == 500
    check(sub.logger, ERROR, "create subscription", "RuntimeError")
    item.status = sub.SubscriptionStatus.ACTIVE
    monkeypatch.setattr(repo, "rotate_key", failure())
    assert (await client.post(path + "/rotate-key", json={})).status_code == 500
    check(sub.logger, ERROR, "rotate API key", item.id, "RuntimeError")
    tenant = Mock(admin_email="probe-admin@example.invalid")
    monkeypatch.setattr("src.repositories.tenant.TenantRepository.get_by_id", AsyncMock(return_value=tenant))
    monkeypatch.setattr(sub.email_service, "send_subscription_pending_notification", failure())
    await sub._notify_tenant_admins(AsyncMock(), item)
    check(sub.logger, WARNING, "notify tenant admins", item.id, "RuntimeError")
    for action in ("approve", "reject"):
        item.status = sub.SubscriptionStatus.PENDING
        ids = [str(item.id), str(uuid4())]
        repo.get_by_id.side_effect = [item, RuntimeError("probe-bulk")]
        result = await client.post(BASE + "/bulk", json={"ids": ids, "action": action, "reason": "probe-reason"})
        assert result.json() == {"succeeded": 1, "failed": [{"id": ids[1], "error": "probe-bulk"}]}
        check(sub.logger, WARNING, "webhook", item.id, action, "RuntimeError")
        check(sub.logger, ERROR, "Bulk action failed", ids[1], "RuntimeError")
    item.status = sub.SubscriptionStatus.PENDING
    monkeypatch.setattr(repo, "update_status", failure())
    assert (await client.post(BASE, json=BODY)).json()["status"] == "pending"
    check(sub.logger, WARNING, "Auto-approve failed", "RuntimeError")


@pytest.fixture
def connector(monkeypatch: Patch) -> tuple:
    template = _mock_template(slug="probe-id", oauth_client_id=CLIENT, oauth_token_url=URL, oauth_registration_url=URL)
    servers = Mock(create=AsyncMock(side_effect=lambda server: server), delete=AsyncMock())
    templates = Mock(get_by_id=AsyncMock(return_value=template))
    service = oauth.ConnectorOAuthService(templates, AsyncMock(), AsyncMock(), servers)
    service.connector_server_repo.get_by_template_and_tenant.return_value = None
    vault = Mock(enabled=False, store_credential=AsyncMock(return_value="probe-path"))
    vault.retrieve_credential = AsyncMock(return_value={"access_token": "probe1"})
    monkeypatch.setattr(oauth, "get_vault_client", lambda: vault)
    provider = Mock(return_value=httpx.Response(200, json={"access_token": "probe2"}))
    monkeypatch.setattr(httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(provider)))
    return service, template, vault, provider


async def test_regression_cab3109_oauth_provider_errors(connector: tuple, check: Check) -> None:
    service, _, _, provider = connector
    provider.return_value = httpx.Response(429, text="probe-body")
    register = partial(service._dynamic_client_registration, URL, "")
    exchange = partial(service._exchange_code_for_tokens, URL, "probe-code", CLIENT, "", "")
    for operation, call in (("DCR", register), ("Token exchange", exchange)):
        with pytest.raises(oauth.ConnectorOAuthError) as error:
            await call()
        assert error.value.status_code == 502
        check(oauth.logger, ERROR, operation, 429)


async def test_regression_cab3109_oauth_registration_success(connector: tuple, check: Check) -> None:
    service, template, _, provider = connector
    template.oauth_client_id = None
    provider.return_value = httpx.Response(201, json={"client_id": CLIENT})
    url, state = await service.initiate_authorize(template, "actor", None)
    assert CLIENT in url and state in url and template.oauth_client_id == CLIENT
    check(oauth.logger, INFO, "DCR success", 201)
    check(oauth.logger, INFO, "cached", template.id)


async def test_regression_cab3109_vault_errors(connector: tuple, check: Check) -> None:
    service, template, vault, _ = connector
    vault.enabled = True
    missing = (oauth.InvalidPath, DEBUG, ("not found in Vault",))
    failed = (RuntimeError, WARNING, ("retrieve provider credentials", "RuntimeError"))
    for error, level, parts in (missing, failed):
        vault._get_client.return_value.secrets.kv.v2.read_secret_version.side_effect = error("probe-path")
        assert service._get_vault_provider_credentials(template.slug) == {}
        check(oauth.logger, level, *parts)


@pytest.mark.parametrize("storage", ["ok", "unavailable", "error"])
async def test_regression_cab3109_connector_events(connector: tuple, check: Check, storage: str) -> None:
    service, template, vault, _ = connector
    if storage != "ok":
        vault.store_credential = failure() if storage == "error" else AsyncMock(return_value=None)
    _, state = await service.initiate_authorize(template, "actor", None)
    service.session_repo.get_by_state.return_value = service.session_repo.create.call_args.args[0]
    server, redirect = await service.handle_callback("probe-code", state)
    assert redirect is None and server.name == template.slug
    assert check(oauth.logger, INFO, "Connected", template.id).server_id == str(server.id)
    if storage != "ok":
        check(oauth.logger, WARNING, "Vault", server.id, "RuntimeError" if storage == "error" else "unavailable")
        return
    assert server.credential_vault_path == "probe-path"
    vault.store_credential, vault.delete_credential = failure(), failure()
    lookup = service.connector_server_repo.get_by_template_and_tenant
    lookup.side_effect = [server, None]
    target = await service.promote(template, None, "dev", "staging", "actor")
    check(oauth.logger, WARNING, "clone Vault", "RuntimeError")
    assert check(oauth.logger, INFO, "Promoted", "dev", "staging").server_id == str(target.id)
    lookup.side_effect = [server, target, server]
    assert await service.promote(template, None, "dev", "staging", "actor") is target
    assert check(oauth.logger, INFO, "Updated", "staging").server_id == str(target.id)
    assert await service.disconnect(template, None) == server.id
    check(oauth.logger, WARNING, "delete Vault", "RuntimeError")
    assert check(oauth.logger, INFO, "Disconnected").server_id == str(server.id)
