"""CAB-2971 — gateway validation must carry deadlines and the stored identity."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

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


@pytest.mark.parametrize("previous", [False, True])
def test_regression_validate_key_deadlines(app_with_tenant_admin, mock_db_session, active_subscription, previous):
    rows = mock_db_session.execute.return_value
    rows.scalar_one_or_none.side_effect = [None, active_subscription] if previous else [active_subscription]
    key, _, _ = APIKeyService.generate_key()
    with TestClient(app_with_tenant_admin) as client:
        response = client.post("/v1/subscriptions/validate-key", json={"api_key": key})

    assert response.status_code == 200
    data = response.json()
    assert data["expires_at"] == active_subscription.expires_at.isoformat()
    if previous:
        assert data["key_expires_at"] == active_subscription.previous_key_expires_at.isoformat()
    else:
        assert "key_expires_at" not in data


def test_regression_validate_oauth_stored_identity_and_expiry(
    app_with_tenant_admin, mock_db_session, active_subscription
):
    mock_db_session.execute.return_value.scalar_one_or_none.return_value = active_subscription
    with TestClient(app_with_tenant_admin) as client:
        response = client.post(
            "/v1/subscriptions/validate-subscription",
            json={"oauth_client_id": "requested-client", "api_id": "orders"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["oauth_client_id"] == active_subscription.oauth_client_id
    assert data["expires_at"] == active_subscription.expires_at.isoformat()
