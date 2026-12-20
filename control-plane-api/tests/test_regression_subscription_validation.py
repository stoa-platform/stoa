"""CAB-2971 — gateway validation must carry deadlines and the stored identity."""

from datetime import UTC, datetime, timedelta
from functools import partial
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.config import settings
from src.database import get_db
from src.models.subscription import Subscription, SubscriptionStatus
from src.services.api_key import APIKeyService


@pytest.fixture
def active_subscription():
    now = datetime.now(UTC).replace(tzinfo=None)
    return Subscription(
        id=uuid4(),
        status=SubscriptionStatus.ACTIVE,
        oauth_client_id="stored-client",
        application_id="orders-app",
        application_name="Orders",
        subscriber_id="caller",
        api_id="orders",
        api_name="Orders",
        tenant_id="demo",
        expires_at=now + timedelta(minutes=2),
        previous_key_expires_at=now + timedelta(minutes=1),
    )


@pytest.fixture(params=["validate-key", "validate-subscription"])
def validation(request, app, client, mock_db_session, gateway_key_headers, monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: mock_db_session)
    body = {"oauth_client_id": "stored-client", "api_id": "orders"}
    if request.param == "validate-key":
        body = {"api_key": APIKeyService.generate_key()[0]}

    return partial(client.post, f"/v1/subscriptions/{request.param}", json=body)


def test_regression_subscription_validation_rejects_anonymous(validation, mock_db_session):
    assert validation().status_code == 401
    mock_db_session.execute.assert_not_called()


@pytest.mark.parametrize("identity", ["app_with_viewer", "app_with_other_tenant"])
def test_regression_subscription_validation_rejects_user_identity(request, identity, validation, mock_db_session):
    request.getfixturevalue(identity)
    assert validation(headers={"Authorization": "Bearer user-token"}).status_code in (401, 403)
    mock_db_session.execute.assert_not_called()


@pytest.mark.parametrize("key", ["", "unknown"])
def test_regression_subscription_validation_rejects_invalid_gateway_key(validation, mock_db_session, key):
    assert validation(headers={"X-Gateway-Key": key}).status_code == 401
    mock_db_session.execute.assert_not_called()


def test_regression_subscription_validation_accepts_gateway(
    validation, mock_db_session, gateway_key_headers, active_subscription
):
    mock_db_session.execute.return_value.scalar_one_or_none.return_value = active_subscription
    response = validation(headers=gateway_key_headers)
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True
    assert data["subscription_id"] == str(active_subscription.id)
    assert data["tenant_id"] == active_subscription.tenant_id
    assert data["api_id"] == active_subscription.api_id


def test_regression_subscription_validation_fails_closed_without_keys(validation, monkeypatch, mock_db_session):
    monkeypatch.setattr(settings, "GATEWAY_API_KEYS", "")
    assert validation().status_code == 503
    mock_db_session.execute.assert_not_called()


@pytest.mark.parametrize("previous", [False, True])
def test_regression_validate_key_deadlines(
    app_with_tenant_admin, mock_db_session, active_subscription, previous, gateway_key_headers
):
    rows = mock_db_session.execute.return_value
    rows.scalar_one_or_none.side_effect = [None, active_subscription] if previous else [active_subscription]
    key, _, _ = APIKeyService.generate_key()
    with TestClient(app_with_tenant_admin) as client:
        response = client.post("/v1/subscriptions/validate-key", json={"api_key": key}, headers=gateway_key_headers)

    assert response.status_code == 200
    data = response.json()
    assert data["expires_at"] == active_subscription.expires_at.isoformat()
    assert response.headers["Deprecation"] == "true"
    assert response.headers["Sunset"] == "2026-06-01"
    assert "validate-subscription" in response.headers["Link"]
    if previous:
        assert data["key_expires_at"] == active_subscription.previous_key_expires_at.isoformat()
    else:
        assert "key_expires_at" not in data


def test_regression_validate_oauth_stored_identity_and_expiry(
    app_with_tenant_admin, mock_db_session, active_subscription, gateway_key_headers
):
    mock_db_session.execute.return_value.scalar_one_or_none.return_value = active_subscription
    with TestClient(app_with_tenant_admin) as client:
        response = client.post(
            "/v1/subscriptions/validate-subscription",
            headers=gateway_key_headers,
            json={"oauth_client_id": "requested-client", "api_id": "orders"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["oauth_client_id"] == active_subscription.oauth_client_id
    assert data["expires_at"] == active_subscription.expires_at.isoformat()
