# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""A gateway key reads the subscription snapshot of its own gateways only (CAB-3221)."""

import hashlib
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from src.config import settings
from src.schemas.subscription import SubscriptionSnapshot
from src.services.subscription_snapshot import SnapshotUnavailable

OWN, OTHER = UUID(int=0xF1), UUID(int=0xF2)
KEYS = {"own": "key-of-the-gateway", "unscoped": "key-without-scope"}
SCOPE = f"{hashlib.sha256(KEYS['own'].encode()).hexdigest()}:{OWN}"
SNAPSHOT = SubscriptionSnapshot(
    gateway_id=OWN, generation=7, generated_at=datetime(2026, 12, 28, 10, tzinfo=UTC), subscriptions=[]
)


@pytest.fixture
def export(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "GATEWAY_API_KEYS", ",".join(KEYS.values()))
    monkeypatch.setattr(settings, "GATEWAY_SUBSCRIPTION_SNAPSHOT_SCOPES", f" {SCOPE.upper()} , ")
    target = "src.routers.gateway_internal.SubscriptionSnapshotService.export"
    with patch(target, new=AsyncMock(return_value=SNAPSHOT)) as mocked:
        yield mocked


def _get(client: TestClient, key: str | None, gateway_id: UUID = OWN):
    headers = {"X-Gateway-Key": key} if key else {}
    return client.get(f"/v1/internal/gateways/{gateway_id}/subscription-snapshot", headers=headers)


def test_regression_cab3221_scoped_key_gets_a_verifiable_snapshot(client: TestClient, export: AsyncMock) -> None:
    response = _get(client, KEYS["own"])
    assert response.status_code == 200, response.text
    body = response.json()
    digest = body.pop("sha256")
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert digest == hashlib.sha256(canonical).hexdigest() == SNAPSHOT.sha256
    export.assert_awaited_once_with(OWN)


@pytest.mark.parametrize(
    ("key", "gateway_id", "status"),
    [(None, OWN, 401), ("unknown", OWN, 401), (KEYS["unscoped"], OWN, 403), (KEYS["own"], OTHER, 403)],
)
def test_regression_cab3221_other_keys_are_refused(
    client: TestClient, export: AsyncMock, key: str | None, gateway_id: UUID, status: int
) -> None:
    response = _get(client, key, gateway_id)
    assert response.status_code == status
    assert "subscriptions" not in response.json()
    export.assert_not_awaited()


@pytest.mark.parametrize(
    ("setting", "value", "status"),
    [
        ("GATEWAY_API_KEYS", "", 503),
        ("GATEWAY_SUBSCRIPTION_SNAPSHOT_SCOPES", "", 403),
        ("GATEWAY_SUBSCRIPTION_SNAPSHOT_SCOPES", f"{SCOPE},*:{OWN}", 503),
        ("GATEWAY_SUBSCRIPTION_SNAPSHOT_SCOPES", KEYS["own"], 503),
    ],
)
def test_regression_cab3221_incomplete_configuration_gives_no_access(
    client: TestClient, export: AsyncMock, monkeypatch, caplog, setting: str, value: str, status: int
) -> None:
    monkeypatch.setattr(settings, setting, value)
    assert _get(client, KEYS["own"]).status_code == status
    assert KEYS["own"] not in caplog.text
    export.assert_not_awaited()


@pytest.mark.parametrize(
    ("outcome", "status"), [({"return_value": None}, 404), ({"side_effect": SnapshotUnavailable}, 503)]
)
def test_regression_cab3221_no_partial_snapshot(client: TestClient, export: AsyncMock, outcome, status: int) -> None:
    export.configure_mock(**outcome)
    response = _get(client, KEYS["own"])
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
