"""Tests for Subscriptions Router — CAB-1436

Covers: /v1/subscriptions CRUD, key rotation, TTL extension, admin approve/revoke/suspend/reactivate,
        tenant list, validate-key endpoint.
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.models.subscription import SubscriptionStatus

SUB_REPO_PATH = "src.routers.subscriptions.SubscriptionRepository"
PLAN_REPO_PATH = "src.routers.subscriptions.PlanRepository"
API_KEY_SVC_PATH = "src.routers.subscriptions.APIKeyService"
PORTAL_APP_REPO_PATH = "src.routers.subscriptions.PortalApplicationRepository"
EMAIL_SVC_PATH = "src.routers.subscriptions.email_service"
KAFKA_SVC_PATH = "src.routers.subscriptions.kafka_service"
PROVISION_PATH = "src.routers.subscriptions.provision_on_approval"
DEPROVISION_PATH = "src.routers.subscriptions.deprovision_on_revocation"
EMIT_CREATED_PATH = "src.routers.subscriptions.emit_subscription_created"
EMIT_APPROVED_PATH = "src.routers.subscriptions.emit_subscription_approved"
EMIT_REVOKED_PATH = "src.routers.subscriptions.emit_subscription_revoked"
EMIT_REJECTED_PATH = "src.routers.subscriptions.emit_subscription_rejected"
EMIT_ROTATED_PATH = "src.routers.subscriptions.emit_subscription_key_rotated"


def _mock_subscription(**overrides):
    """Build a MagicMock that mimics a Subscription ORM object."""
    mock = MagicMock()
    sid = uuid4()
    defaults = {
        "id": sid,
        "application_id": "00000000-0000-4000-8000-000000000001",
        "application_name": "Test App",
        "subscriber_id": "tenant-admin-user-id",
        "subscriber_email": "admin@acme.com",
        "api_id": "api-1",
        "api_name": "Test API",
        "api_version": "1.0",
        "tenant_id": "acme",
        "plan_id": str(uuid4()),
        "plan_name": "Basic",
        "api_key_hash": "hash123",
        "api_key_prefix": "stoa_sk_",
        "oauth_client_id": "kc-client-app-1",
        "status": SubscriptionStatus.ACTIVE,
        "status_reason": None,
        "expires_at": None,
        "previous_key_expires_at": None,
        "previous_api_key_hash": None,
        "last_rotated_at": None,
        "rotation_count": 0,
        "ttl_extension_count": 0,
        "ttl_total_extended_days": 0,
        "approved_at": None,
        "revoked_at": None,
        "approved_by": None,
        "revoked_by": None,
        "rejected_by": None,
        "rejected_at": None,
        "provisioning_status": "none",
        "gateway_app_id": None,
        "provisioning_error": None,
        "provisioned_at": None,
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow(),
    }
    defaults.update(overrides)
    for k, v in defaults.items():
        setattr(mock, k, v)
    return mock


def _mock_sub_response(sub):
    """Mock SubscriptionResponse from a subscription mock."""
    from src.schemas.subscription import SubscriptionStatusEnum

    resp = MagicMock()
    resp.id = sub.id
    resp.application_id = sub.application_id
    resp.application_name = sub.application_name
    resp.subscriber_id = sub.subscriber_id
    resp.subscriber_email = sub.subscriber_email
    resp.api_id = sub.api_id
    resp.api_name = sub.api_name
    resp.api_version = sub.api_version
    resp.tenant_id = sub.tenant_id
    resp.plan_id = sub.plan_id
    resp.plan_name = sub.plan_name
    resp.oauth_client_id = getattr(sub, "oauth_client_id", None)
    resp.api_key_prefix = sub.api_key_prefix
    resp.status = SubscriptionStatusEnum(sub.status.value)
    resp.status_reason = sub.status_reason
    resp.created_at = sub.created_at
    resp.updated_at = sub.updated_at
    resp.approved_at = sub.approved_at
    resp.expires_at = sub.expires_at
    resp.revoked_at = sub.revoked_at
    resp.approved_by = sub.approved_by
    resp.revoked_by = sub.revoked_by
    resp.rejected_by = sub.rejected_by
    resp.rejected_at = sub.rejected_at
    resp.provisioning_status = sub.provisioning_status
    resp.gateway_app_id = sub.gateway_app_id
    resp.provisioning_error = sub.provisioning_error
    resp.provisioned_at = sub.provisioned_at
    return resp


# ============== Create Subscription ==============


class TestCreateSubscription:
    """POST /v1/subscriptions"""

    def test_create_success_auto_approve(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.ACTIVE)
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_application_and_api = AsyncMock(return_value=None)
        mock_sub_repo.create = AsyncMock(return_value=sub)
        mock_sub_repo.update_status = AsyncMock(return_value=sub)

        mock_plan_repo = MagicMock()
        mock_plan = MagicMock()
        mock_plan.requires_approval = False
        mock_plan_repo.get_by_id = AsyncMock(return_value=mock_plan)

        mock_portal_app_repo = MagicMock()
        mock_portal_app = MagicMock(tenant_id="acme", owner_id="viewer-user-id")
        mock_portal_app.keycloak_client_id = "kc-client-app-1"
        mock_portal_app_repo.get_by_id = AsyncMock(return_value=mock_portal_app)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(PLAN_REPO_PATH, return_value=mock_plan_repo),
            patch(PORTAL_APP_REPO_PATH, return_value=mock_portal_app_repo),
            patch(EMIT_CREATED_PATH, new=AsyncMock()),
            patch(EMIT_APPROVED_PATH, new=AsyncMock()),
            patch(PROVISION_PATH, new=AsyncMock()),
            TestClient(app_with_tenant_admin) as client,
        ):
            resp = client.post(
                "/v1/subscriptions",
                json={
                    "application_id": "00000000-0000-4000-8000-000000000001",
                    "application_name": "Test App",
                    "api_id": "api-1",
                    "api_name": "Test API",
                    "api_version": "1.0",
                    "tenant_id": "acme",
                },
            )

        assert resp.status_code == 201
        data = resp.json()
        # OAuth2 flow: no API key returned, subscription response instead
        assert "id" in data
        assert data["application_id"] == "00000000-0000-4000-8000-000000000001"

    def test_create_409_existing_subscription(self, app_with_tenant_admin, mock_db_session):
        existing = _mock_subscription()
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_application_and_api = AsyncMock(return_value=existing)

        app = MagicMock(tenant_id="acme", owner_id="viewer-user-id")
        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(PORTAL_APP_REPO_PATH, return_value=MagicMock(get_by_id=AsyncMock(return_value=app))),
            TestClient(app_with_tenant_admin) as client,
        ):
            resp = client.post(
                "/v1/subscriptions",
                json={
                    "application_id": "00000000-0000-4000-8000-000000000001",
                    "application_name": "Test App",
                    "api_id": "api-1",
                    "api_name": "Test API",
                    "api_version": "1.0",
                    "tenant_id": "acme",
                },
            )

        assert resp.status_code == 409
        assert "already exists" in resp.json()["detail"]

    def test_create_no_plan_auto_approves(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.ACTIVE, plan_id=None)
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_application_and_api = AsyncMock(return_value=None)
        mock_sub_repo.create = AsyncMock(return_value=sub)
        mock_sub_repo.update_status = AsyncMock(return_value=sub)

        mock_portal_app_repo = MagicMock()
        mock_portal_app = MagicMock(tenant_id="acme", owner_id="viewer-user-id")
        mock_portal_app.keycloak_client_id = "kc-client-app-1"
        mock_portal_app_repo.get_by_id = AsyncMock(return_value=mock_portal_app)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(PORTAL_APP_REPO_PATH, return_value=mock_portal_app_repo),
            patch(EMIT_CREATED_PATH, new=AsyncMock()),
            patch(EMIT_APPROVED_PATH, new=AsyncMock()),
            patch(PROVISION_PATH, new=AsyncMock()),
            TestClient(app_with_tenant_admin) as client,
        ):
            resp = client.post(
                "/v1/subscriptions",
                json={
                    "application_id": "00000000-0000-4000-8000-000000000001",
                    "application_name": "Test App",
                    "api_id": "api-1",
                    "api_name": "Test API",
                    "api_version": "1.0",
                    "tenant_id": "acme",
                    "plan_id": None,
                },
            )

        assert resp.status_code == 201


# ============== List My Subscriptions ==============


class TestListMySubscriptions:
    """GET /v1/subscriptions/my"""

    def test_list_my_success(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription()
        mock_sub_repo = MagicMock()
        mock_sub_repo.list_by_subscriber = AsyncMock(return_value=([sub], 1))

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch("src.routers.subscriptions.SubscriptionResponse") as MockResp,
        ):
            MockResp.model_validate.return_value = _mock_sub_response(sub)
            with TestClient(app_with_tenant_admin) as client:
                resp = client.get("/v1/subscriptions/my")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1

    def test_list_my_empty(self, app_with_tenant_admin, mock_db_session):
        mock_sub_repo = MagicMock()
        mock_sub_repo.list_by_subscriber = AsyncMock(return_value=([], 0))

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/subscriptions/my")

        assert resp.status_code == 200
        assert resp.json()["total"] == 0

    def test_list_my_with_status_filter(self, app_with_tenant_admin, mock_db_session):
        mock_sub_repo = MagicMock()
        mock_sub_repo.list_by_subscriber = AsyncMock(return_value=([], 0))

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/subscriptions/my?status=active")

        assert resp.status_code == 200
        mock_sub_repo.list_by_subscriber.assert_called_once()


# ============== Get Subscription ==============


class TestGetSubscription:
    """GET /v1/subscriptions/{subscription_id}"""

    def test_get_success_as_subscriber(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(subscriber_id="tenant-admin-user-id")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch("src.routers.subscriptions.SubscriptionResponse") as MockResp,
        ):
            MockResp.model_validate.return_value = _mock_sub_response(sub)
            with TestClient(app_with_tenant_admin) as client:
                resp = client.get(f"/v1/subscriptions/{sub.id}")

        assert resp.status_code == 200

    def test_get_404(self, app_with_tenant_admin, mock_db_session):
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=None)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.get(f"/v1/subscriptions/{uuid4()}")

        assert resp.status_code == 404

    def test_get_403_wrong_user(self, app_with_other_tenant, mock_db_session):
        sub = _mock_subscription(subscriber_id="tenant-admin-user-id", tenant_id="acme")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_other_tenant) as client:
            resp = client.get(f"/v1/subscriptions/{sub.id}")

        assert resp.status_code == 403


# ============== Cancel Subscription ==============


class TestCancelSubscription:
    """DELETE /v1/subscriptions/{subscription_id}"""

    def test_cancel_success(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(subscriber_id="tenant-admin-user-id", status=SubscriptionStatus.ACTIVE)
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)
        mock_sub_repo.update_status = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.delete(f"/v1/subscriptions/{sub.id}")

        assert resp.status_code == 204

    def test_cancel_400_wrong_status(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(subscriber_id="tenant-admin-user-id", status=SubscriptionStatus.REVOKED)
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.delete(f"/v1/subscriptions/{sub.id}")

        assert resp.status_code == 400

    def test_cancel_403_not_owner(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(subscriber_id="someone-else-id", status=SubscriptionStatus.ACTIVE)
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.delete(f"/v1/subscriptions/{sub.id}")

        assert resp.status_code == 403


# ============== Rotate API Key ==============


class TestRotateApiKey:
    """POST /v1/subscriptions/{subscription_id}/rotate-key"""

    def test_rotate_success(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(
            subscriber_id="tenant-admin-user-id",
            status=SubscriptionStatus.ACTIVE,
            previous_key_expires_at=None,
        )
        rotated = _mock_subscription(
            subscriber_id="tenant-admin-user-id",
            status=SubscriptionStatus.ACTIVE,
            rotation_count=1,
            previous_key_expires_at=datetime.utcnow() + timedelta(hours=24),
        )
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)
        mock_sub_repo.rotate_key = AsyncMock(return_value=rotated)

        mock_email = MagicMock()
        mock_email.send_key_rotation_notification = AsyncMock()

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(API_KEY_SVC_PATH) as MockKey,
            patch(EMAIL_SVC_PATH, mock_email),
            patch(EMIT_ROTATED_PATH, new_callable=lambda: lambda: AsyncMock()),
        ):
            MockKey.generate_key.return_value = ("stoa_sk_newkey", "new-hash", "stoa_sk_")
            with TestClient(app_with_tenant_admin) as client:
                resp = client.post(
                    f"/v1/subscriptions/{sub.id}/rotate-key",
                    json={"grace_period_hours": 24},
                )

        assert resp.status_code == 200
        data = resp.json()
        assert "new_api_key" in data
        assert data["rotation_count"] == 1

    def test_rotate_400_wrong_status(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(subscriber_id="tenant-admin-user-id", status=SubscriptionStatus.SUSPENDED)
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(API_KEY_SVC_PATH) as MockKey,
        ):
            MockKey.generate_key.return_value = ("stoa_sk_newkey", "new-hash", "stoa_sk_")
            with TestClient(app_with_tenant_admin) as client:
                resp = client.post(f"/v1/subscriptions/{sub.id}/rotate-key", json={"grace_period_hours": 24})

        assert resp.status_code == 400

    def test_rotate_400_grace_period_active(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(
            subscriber_id="tenant-admin-user-id",
            status=SubscriptionStatus.ACTIVE,
            previous_key_expires_at=datetime.utcnow() + timedelta(hours=12),
        )
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(API_KEY_SVC_PATH) as MockKey,
        ):
            MockKey.generate_key.return_value = ("stoa_sk_newkey", "new-hash", "stoa_sk_")
            with TestClient(app_with_tenant_admin) as client:
                resp = client.post(f"/v1/subscriptions/{sub.id}/rotate-key", json={"grace_period_hours": 24})

        assert resp.status_code == 400

    def test_rotate_403_not_owner(self, app_with_other_tenant, mock_db_session):
        sub = _mock_subscription(subscriber_id="tenant-admin-user-id", status=SubscriptionStatus.ACTIVE)
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(API_KEY_SVC_PATH) as MockKey,
        ):
            MockKey.generate_key.return_value = ("stoa_sk_newkey", "new-hash", "stoa_sk_")
            with TestClient(app_with_other_tenant) as client:
                resp = client.post(f"/v1/subscriptions/{sub.id}/rotate-key", json={"grace_period_hours": 24})

        assert resp.status_code == 403


# ============== Rotation Info ==============


class TestGetRotationInfo:
    """GET /v1/subscriptions/{subscription_id}/rotation-info"""

    def test_rotation_info_success(self, app_with_tenant_admin, mock_db_session):
        from src.schemas.subscription import SubscriptionStatusEnum, SubscriptionWithRotationInfo

        sub = _mock_subscription(
            subscriber_id="tenant-admin-user-id",
            rotation_count=2,
            previous_key_expires_at=None,
            last_rotated_at=datetime.utcnow(),
        )
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        # Build a real SubscriptionWithRotationInfo to avoid FastAPI serialization issues
        rotation_info = SubscriptionWithRotationInfo(
            id=sub.id,
            application_id=sub.application_id,
            application_name=sub.application_name,
            subscriber_id=sub.subscriber_id,
            subscriber_email=sub.subscriber_email,
            api_id=sub.api_id,
            api_name=sub.api_name,
            api_version=sub.api_version,
            tenant_id=sub.tenant_id,
            plan_id=sub.plan_id,
            plan_name=sub.plan_name,
            api_key_prefix=sub.api_key_prefix,
            status=SubscriptionStatusEnum.ACTIVE,
            status_reason=None,
            created_at=sub.created_at,
            updated_at=sub.updated_at,
            approved_at=None,
            expires_at=None,
            revoked_at=None,
            approved_by=None,
            revoked_by=None,
            rotation_count=2,
            has_active_grace_period=False,
        )

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch("src.routers.subscriptions.SubscriptionWithRotationInfo") as MockResp,
        ):
            MockResp.model_validate.return_value = rotation_info
            with TestClient(app_with_tenant_admin) as client:
                resp = client.get(f"/v1/subscriptions/{sub.id}/rotation-info")

        assert resp.status_code == 200

    def test_rotation_info_404(self, app_with_tenant_admin, mock_db_session):
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=None)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.get(f"/v1/subscriptions/{uuid4()}/rotation-info")

        assert resp.status_code == 404


# ============== TTL Extension ==============


class TestExtendTTL:
    """PATCH /v1/subscriptions/{subscription_id}/ttl"""

    def test_extend_ttl_success(self, app_with_tenant_admin, mock_db_session):
        future_expires = datetime.utcnow() + timedelta(days=30)
        sub = _mock_subscription(
            subscriber_id="tenant-admin-user-id",
            status=SubscriptionStatus.ACTIVE,
            expires_at=future_expires,
            ttl_extension_count=0,
            ttl_total_extended_days=0,
        )
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        mock_kafka = MagicMock()
        mock_kafka.publish = AsyncMock()

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(KAFKA_SVC_PATH, mock_kafka),
            TestClient(app_with_tenant_admin) as client,
        ):
            resp = client.patch(
                f"/v1/subscriptions/{sub.id}/ttl",
                json={"extend_days": 7, "reason": "More time needed"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["ttl_extension_count"] == 1

    def test_extend_ttl_409_not_active(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(
            subscriber_id="tenant-admin-user-id",
            status=SubscriptionStatus.SUSPENDED,
            expires_at=datetime.utcnow() + timedelta(days=30),
        )
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.patch(
                f"/v1/subscriptions/{sub.id}/ttl",
                json={"extend_days": 7, "reason": "reason"},
            )

        assert resp.status_code == 409

    def test_extend_ttl_409_max_extensions_reached(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(
            subscriber_id="tenant-admin-user-id",
            status=SubscriptionStatus.ACTIVE,
            expires_at=datetime.utcnow() + timedelta(days=30),
            ttl_extension_count=2,
            ttl_total_extended_days=14,
        )
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.patch(
                f"/v1/subscriptions/{sub.id}/ttl",
                json={"extend_days": 7, "reason": "reason"},
            )

        assert resp.status_code == 409

    def test_extend_ttl_403_wrong_tenant(self, app_with_other_tenant, mock_db_session):
        sub = _mock_subscription(tenant_id="acme", status=SubscriptionStatus.ACTIVE)
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_other_tenant) as client:
            resp = client.patch(
                f"/v1/subscriptions/{sub.id}/ttl",
                json={"extend_days": 7, "reason": "reason"},
            )

        assert resp.status_code == 403


# ============== List Tenant Subscriptions ==============


class TestListTenantSubscriptions:
    """GET /v1/subscriptions/tenant/{tenant_id}"""

    def test_list_tenant_success(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription()
        mock_sub_repo = MagicMock()
        mock_sub_repo.list_by_tenant = AsyncMock(return_value=([sub], 1))

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch("src.routers.subscriptions.SubscriptionResponse") as MockResp,
        ):
            MockResp.model_validate.return_value = _mock_sub_response(sub)
            with TestClient(app_with_tenant_admin) as client:
                resp = client.get("/v1/subscriptions/tenant/acme")

        assert resp.status_code == 200
        assert resp.json()["total"] == 1

    def test_list_tenant_403_wrong_tenant(self, app_with_other_tenant, mock_db_session):
        with TestClient(app_with_other_tenant) as client:
            resp = client.get("/v1/subscriptions/tenant/acme")

        assert resp.status_code == 403


# ============== List Pending Subscriptions ==============


class TestListPendingSubscriptions:
    """GET /v1/subscriptions/tenant/{tenant_id}/pending"""

    def test_list_pending_success(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.PENDING)
        mock_sub_repo = MagicMock()
        mock_sub_repo.list_pending = AsyncMock(return_value=([sub], 1))

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch("src.routers.subscriptions.SubscriptionResponse") as MockResp,
        ):
            MockResp.model_validate.return_value = _mock_sub_response(sub)
            with TestClient(app_with_tenant_admin) as client:
                resp = client.get("/v1/subscriptions/tenant/acme/pending")

        assert resp.status_code == 200

    def test_list_pending_empty(self, app_with_tenant_admin, mock_db_session):
        mock_sub_repo = MagicMock()
        mock_sub_repo.list_pending = AsyncMock(return_value=([], 0))

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/subscriptions/tenant/acme/pending")

        assert resp.status_code == 200
        assert resp.json()["total"] == 0


# ============== Approve Subscription ==============


class TestApproveSubscription:
    """POST /v1/subscriptions/{subscription_id}/approve"""

    def test_approve_success(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.PENDING, tenant_id="acme")
        approved = _mock_subscription(status=SubscriptionStatus.ACTIVE, tenant_id="acme")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)
        mock_sub_repo.update_status = AsyncMock(return_value=approved)
        mock_sub_repo.set_expiration = AsyncMock()

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch("src.routers.subscriptions.SubscriptionResponse") as MockResp,
            patch(EMIT_APPROVED_PATH, new=AsyncMock()),
            patch(PROVISION_PATH, new=AsyncMock()),
        ):
            MockResp.model_validate.return_value = _mock_sub_response(approved)
            with TestClient(app_with_tenant_admin) as client:
                resp = client.post(f"/v1/subscriptions/{sub.id}/approve", json={})

        assert resp.status_code == 200

    def test_approve_400_not_pending(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.ACTIVE, tenant_id="acme")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.post(f"/v1/subscriptions/{sub.id}/approve", json={})

        assert resp.status_code == 400

    def test_approve_404(self, app_with_tenant_admin, mock_db_session):
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=None)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.post(f"/v1/subscriptions/{uuid4()}/approve", json={})

        assert resp.status_code == 404

    def test_approve_403_wrong_tenant(self, app_with_other_tenant, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.PENDING, tenant_id="acme")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_other_tenant) as client:
            resp = client.post(f"/v1/subscriptions/{sub.id}/approve", json={})

        assert resp.status_code == 403


# ============== Revoke Subscription ==============


class TestRevokeSubscription:
    """POST /v1/subscriptions/{subscription_id}/revoke"""

    def test_revoke_success(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.ACTIVE, tenant_id="acme")
        revoked = _mock_subscription(status=SubscriptionStatus.REVOKED, tenant_id="acme")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)
        mock_sub_repo.update_status = AsyncMock(return_value=revoked)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch("src.routers.subscriptions.SubscriptionResponse") as MockResp,
            patch(EMIT_REVOKED_PATH, new=AsyncMock()),
            patch(DEPROVISION_PATH, new=AsyncMock()),
        ):
            MockResp.model_validate.return_value = _mock_sub_response(revoked)
            with TestClient(app_with_tenant_admin) as client:
                resp = client.post(
                    f"/v1/subscriptions/{sub.id}/revoke",
                    json={"reason": "Policy violation"},
                )

        assert resp.status_code == 200

    def test_revoke_400_already_revoked(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.REVOKED, tenant_id="acme")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.post(
                f"/v1/subscriptions/{sub.id}/revoke",
                json={"reason": "already revoked"},
            )

        assert resp.status_code == 400


# ============== Suspend Subscription ==============


class TestSuspendSubscription:
    """POST /v1/subscriptions/{subscription_id}/suspend"""

    def test_suspend_success(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.ACTIVE, tenant_id="acme")
        suspended = _mock_subscription(status=SubscriptionStatus.SUSPENDED, tenant_id="acme")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)
        mock_sub_repo.update_status = AsyncMock(return_value=suspended)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch("src.routers.subscriptions.SubscriptionResponse") as MockResp,
        ):
            MockResp.model_validate.return_value = _mock_sub_response(suspended)
            with TestClient(app_with_tenant_admin) as client:
                resp = client.post(f"/v1/subscriptions/{sub.id}/suspend")

        assert resp.status_code == 200

    def test_suspend_400_not_active(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.SUSPENDED, tenant_id="acme")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.post(f"/v1/subscriptions/{sub.id}/suspend")

        assert resp.status_code == 400


# ============== Reactivate Subscription ==============


class TestReactivateSubscription:
    """POST /v1/subscriptions/{subscription_id}/reactivate"""

    def test_reactivate_success(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.SUSPENDED, tenant_id="acme")
        reactivated = _mock_subscription(status=SubscriptionStatus.ACTIVE, tenant_id="acme")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)
        mock_sub_repo.update_status = AsyncMock(return_value=reactivated)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch("src.routers.subscriptions.SubscriptionResponse") as MockResp,
        ):
            MockResp.model_validate.return_value = _mock_sub_response(reactivated)
            with TestClient(app_with_tenant_admin) as client:
                resp = client.post(f"/v1/subscriptions/{sub.id}/reactivate")

        assert resp.status_code == 200

    def test_reactivate_400_not_suspended(self, app_with_tenant_admin, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.ACTIVE, tenant_id="acme")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.post(f"/v1/subscriptions/{sub.id}/reactivate")

        assert resp.status_code == 400


# ============== Validate API Key ==============


class TestValidateApiKey:
    """POST /v1/subscriptions/validate-key with gateway identity."""

    @pytest.fixture(autouse=True)
    def gateway_identity(self, app, mock_db_session, gateway_key_headers, monkeypatch):
        from src.database import get_db

        async def override_get_db():
            yield mock_db_session

        monkeypatch.setitem(app.dependency_overrides, get_db, override_get_db)
        self.headers = gateway_key_headers

    def test_validate_key_success(self, app, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.ACTIVE, expires_at=None)

        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_api_key_hash = AsyncMock(return_value=sub)
        mock_sub_repo.get_by_previous_key_hash = AsyncMock(return_value=None)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(API_KEY_SVC_PATH) as MockKey,
        ):
            MockKey.validate_format.return_value = True
            MockKey.hash_key.return_value = "hash123"
            with TestClient(app) as client:
                client.headers.update(self.headers)
                resp = client.post("/v1/subscriptions/validate-key?api_key=stoa_sk_validkey123")

        assert resp.status_code == 200
        data = resp.json()
        assert data["valid"] is True

    def test_validate_key_401_invalid_format(self, app, mock_db_session):
        with patch(API_KEY_SVC_PATH) as MockKey:
            MockKey.validate_format.return_value = False
            with TestClient(app) as client:
                client.headers.update(self.headers)
                resp = client.post("/v1/subscriptions/validate-key?api_key=badformat")

        assert resp.status_code == 401
        assert "Invalid API key format" in resp.json()["detail"]

    def test_validate_key_401_not_found(self, app, mock_db_session):
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_api_key_hash = AsyncMock(return_value=None)
        mock_sub_repo.get_by_previous_key_hash = AsyncMock(return_value=None)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(API_KEY_SVC_PATH) as MockKey,
        ):
            MockKey.validate_format.return_value = True
            MockKey.hash_key.return_value = "hash-not-found"
            with TestClient(app) as client:
                client.headers.update(self.headers)
                resp = client.post("/v1/subscriptions/validate-key?api_key=stoa_sk_validkey123")

        assert resp.status_code == 401
        assert resp.json()["detail"] == "API key not found"

    def test_validate_key_403_not_active(self, app, mock_db_session):
        sub = _mock_subscription(status=SubscriptionStatus.REVOKED)
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_api_key_hash = AsyncMock(return_value=sub)
        mock_sub_repo.get_by_previous_key_hash = AsyncMock(return_value=None)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(API_KEY_SVC_PATH) as MockKey,
        ):
            MockKey.validate_format.return_value = True
            MockKey.hash_key.return_value = "hash123"
            with TestClient(app) as client:
                client.headers.update(self.headers)
                resp = client.post("/v1/subscriptions/validate-key?api_key=stoa_sk_validkey123")

        assert resp.status_code == 403

    def test_validate_key_success_previous_key_grace_period(self, app, mock_db_session):
        sub = _mock_subscription(
            status=SubscriptionStatus.ACTIVE,
            previous_key_expires_at=datetime.utcnow() + timedelta(hours=12),
        )
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_api_key_hash = AsyncMock(return_value=None)
        mock_sub_repo.get_by_previous_key_hash = AsyncMock(return_value=sub)

        with (
            patch(SUB_REPO_PATH, return_value=mock_sub_repo),
            patch(API_KEY_SVC_PATH) as MockKey,
        ):
            MockKey.validate_format.return_value = True
            MockKey.hash_key.return_value = "old-hash"
            with TestClient(app) as client:
                client.headers.update(self.headers)
                resp = client.post("/v1/subscriptions/validate-key?api_key=stoa_sk_oldkey123")

        assert resp.status_code == 200
        data = resp.json()
        assert data["valid"] is True
        assert data.get("using_previous_key") is True


# ============== Reject Subscription (CAB-1635) ==============


class TestRejectSubscription:
    """POST /v1/subscriptions/{id}/reject"""

    def test_reject_pending_subscription(self, app_with_tenant_admin, mock_db_session):
        """Happy path: reject a pending subscription stores reason and actor."""
        sub = _mock_subscription(status=SubscriptionStatus.PENDING)
        rejected_sub = _mock_subscription(
            id=sub.id,
            status=SubscriptionStatus.REJECTED,
            status_reason="Not suitable for this API",
            rejected_by="tenant-admin-user-id",
            rejected_at=datetime.utcnow(),
        )
        mock_repo = MagicMock()
        mock_repo.get_by_id = AsyncMock(return_value=sub)
        mock_repo.update_status = AsyncMock(return_value=rejected_sub)

        with (
            patch(SUB_REPO_PATH, return_value=mock_repo),
            patch(EMIT_REJECTED_PATH, new=AsyncMock()),
            TestClient(app_with_tenant_admin) as client,
        ):
            resp = client.post(
                f"/v1/subscriptions/{sub.id}/reject",
                json={"reason": "Not suitable for this API"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "rejected"
        mock_repo.update_status.assert_awaited_once()
        call_args = mock_repo.update_status.call_args
        assert call_args[1].get("reason") or call_args[0][2] == "Not suitable for this API"

    def test_reject_non_pending_returns_400(self, app_with_tenant_admin, mock_db_session):
        """Cannot reject a subscription that is not pending."""
        sub = _mock_subscription(status=SubscriptionStatus.ACTIVE)
        mock_repo = MagicMock()
        mock_repo.get_by_id = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.post(
                f"/v1/subscriptions/{sub.id}/reject",
                json={"reason": "Some reason"},
            )

        assert resp.status_code == 400
        assert "active" in resp.json()["detail"].lower()

    def test_reject_stores_reason_and_actor(self, app_with_tenant_admin, mock_db_session):
        """Verify that reason and actor_id are passed to update_status."""
        sub = _mock_subscription(status=SubscriptionStatus.PENDING)
        rejected_sub = _mock_subscription(
            id=sub.id,
            status=SubscriptionStatus.REJECTED,
            status_reason="ToS violation",
            rejected_by="tenant-admin-user-id",
            rejected_at=datetime.utcnow(),
        )
        mock_repo = MagicMock()
        mock_repo.get_by_id = AsyncMock(return_value=sub)
        mock_repo.update_status = AsyncMock(return_value=rejected_sub)

        with (
            patch(SUB_REPO_PATH, return_value=mock_repo),
            patch(EMIT_REJECTED_PATH, new=AsyncMock()) as mock_emit,
            TestClient(app_with_tenant_admin) as client,
        ):
            resp = client.post(
                f"/v1/subscriptions/{sub.id}/reject",
                json={"reason": "ToS violation"},
            )

        assert resp.status_code == 200
        # Verify update_status called with REJECTED + reason + actor
        call_args = mock_repo.update_status.call_args
        assert call_args[0][1] == SubscriptionStatus.REJECTED
        assert call_args[1].get("reason") or call_args[0][2] == "ToS violation"
        # Verify webhook emitted
        mock_emit.assert_awaited_once()


# ============== Bulk Actions (CAB-1635) ==============


class TestBulkSubscriptionAction:
    """POST /v1/subscriptions/bulk"""

    def test_bulk_approve_multiple(self, app_with_tenant_admin, mock_db_session):
        """Approve multiple pending subscriptions in one call."""
        sub1 = _mock_subscription(status=SubscriptionStatus.PENDING)
        sub2 = _mock_subscription(status=SubscriptionStatus.PENDING)
        approved1 = _mock_subscription(id=sub1.id, status=SubscriptionStatus.ACTIVE)
        approved2 = _mock_subscription(id=sub2.id, status=SubscriptionStatus.ACTIVE)

        mock_repo = MagicMock()
        mock_repo.get_by_id = AsyncMock(side_effect=[sub1, sub2])
        mock_repo.update_status = AsyncMock(side_effect=[approved1, approved2])

        with (
            patch(SUB_REPO_PATH, return_value=mock_repo),
            patch(EMIT_APPROVED_PATH, new=AsyncMock()),
            patch(PROVISION_PATH, new=AsyncMock()),
            TestClient(app_with_tenant_admin) as client,
        ):
            resp = client.post(
                "/v1/subscriptions/bulk",
                json={
                    "ids": [str(sub1.id), str(sub2.id)],
                    "action": "approve",
                },
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["succeeded"] == 2
        assert data["failed"] == []

    def test_bulk_reject_multiple(self, app_with_tenant_admin, mock_db_session):
        """Reject multiple pending subscriptions with a reason."""
        sub1 = _mock_subscription(status=SubscriptionStatus.PENDING)
        sub2 = _mock_subscription(status=SubscriptionStatus.PENDING)
        rejected1 = _mock_subscription(id=sub1.id, status=SubscriptionStatus.REJECTED)
        rejected2 = _mock_subscription(id=sub2.id, status=SubscriptionStatus.REJECTED)

        mock_repo = MagicMock()
        mock_repo.get_by_id = AsyncMock(side_effect=[sub1, sub2])
        mock_repo.update_status = AsyncMock(side_effect=[rejected1, rejected2])

        with (
            patch(SUB_REPO_PATH, return_value=mock_repo),
            patch(EMIT_REJECTED_PATH, new=AsyncMock()),
            TestClient(app_with_tenant_admin) as client,
        ):
            resp = client.post(
                "/v1/subscriptions/bulk",
                json={
                    "ids": [str(sub1.id), str(sub2.id)],
                    "action": "reject",
                    "reason": "Batch cleanup",
                },
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["succeeded"] == 2
        assert data["failed"] == []

    def test_bulk_max_50_limit(self, app_with_tenant_admin, mock_db_session):
        """Bulk action rejects more than 50 items via schema validation."""
        ids = [str(uuid4()) for _ in range(51)]
        with TestClient(app_with_tenant_admin) as client:
            resp = client.post(
                "/v1/subscriptions/bulk",
                json={"ids": ids, "action": "approve"},
            )

        assert resp.status_code == 422  # Pydantic validation error

    def test_bulk_partial_failure(self, app_with_tenant_admin, mock_db_session):
        """Mixed results: one approved, one not found."""
        sub1 = _mock_subscription(status=SubscriptionStatus.PENDING)
        approved1 = _mock_subscription(id=sub1.id, status=SubscriptionStatus.ACTIVE)
        missing_id = uuid4()

        mock_repo = MagicMock()
        mock_repo.get_by_id = AsyncMock(side_effect=[sub1, None])
        mock_repo.update_status = AsyncMock(return_value=approved1)

        with (
            patch(SUB_REPO_PATH, return_value=mock_repo),
            patch(EMIT_APPROVED_PATH, new=AsyncMock()),
            patch(PROVISION_PATH, new=AsyncMock()),
            TestClient(app_with_tenant_admin) as client,
        ):
            resp = client.post(
                "/v1/subscriptions/bulk",
                json={
                    "ids": [str(sub1.id), str(missing_id)],
                    "action": "approve",
                },
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["succeeded"] == 1
        assert len(data["failed"]) == 1
        assert data["failed"][0]["error"] == "Subscription not found"


# ============== Subscription Stats (CAB-1635) ==============


class TestSubscriptionStats:
    """GET /v1/subscriptions/tenant/{tid}/stats"""

    def test_stats_returns_counts_and_avg_time(self, app_with_tenant_admin, mock_db_session):
        """Stats endpoint returns by_status counts and avg approval time."""
        mock_repo = MagicMock()
        mock_repo.get_stats = AsyncMock(
            return_value={
                "total": 10,
                "by_status": {"pending": 2, "active": 5, "rejected": 1, "revoked": 1, "expired": 1},
                "recent_24h": 3,
                "avg_approval_time_hours": 4.5,
            }
        )

        with patch(SUB_REPO_PATH, return_value=mock_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/subscriptions/tenant/acme/stats")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 10
        assert data["by_status"]["pending"] == 2
        assert data["by_status"]["active"] == 5
        assert data["recent_24h"] == 3
        assert data["avg_approval_time_hours"] == 4.5


# ============== Environment Filter (CAB-1665) ==============


class TestSubscriptionsEnvironmentFilter:
    """Environment query param on list endpoints — CAB-1665."""

    def test_list_my_with_environment(self, app_with_tenant_admin, mock_db_session):
        """GET /v1/subscriptions/my?environment=prod forwards to repo."""
        mock_sub_repo = MagicMock()
        mock_sub_repo.list_by_subscriber = AsyncMock(return_value=([], 0))

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/subscriptions/my?environment=prod")

        assert resp.status_code == 200
        call_kwargs = mock_sub_repo.list_by_subscriber.call_args[1]
        assert call_kwargs["environment"] == "prod"

    def test_list_my_without_environment(self, app_with_tenant_admin, mock_db_session):
        """GET /v1/subscriptions/my without environment passes None."""
        mock_sub_repo = MagicMock()
        mock_sub_repo.list_by_subscriber = AsyncMock(return_value=([], 0))

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/subscriptions/my")

        assert resp.status_code == 200
        call_kwargs = mock_sub_repo.list_by_subscriber.call_args[1]
        assert call_kwargs["environment"] is None

    def test_list_tenant_with_environment(self, app_with_tenant_admin, mock_db_session):
        """GET /v1/subscriptions/tenant/{id}?environment=staging forwards to repo."""
        mock_sub_repo = MagicMock()
        mock_sub_repo.list_by_tenant = AsyncMock(return_value=([], 0))

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/subscriptions/tenant/acme?environment=staging")

        assert resp.status_code == 200
        call_kwargs = mock_sub_repo.list_by_tenant.call_args[1]
        assert call_kwargs["environment"] == "staging"

    def test_list_tenant_without_environment(self, app_with_tenant_admin, mock_db_session):
        """GET /v1/subscriptions/tenant/{id} without environment passes None."""
        mock_sub_repo = MagicMock()
        mock_sub_repo.list_by_tenant = AsyncMock(return_value=([], 0))

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.get("/v1/subscriptions/tenant/acme")

        assert resp.status_code == 200
        call_kwargs = mock_sub_repo.list_by_tenant.call_args[1]
        assert call_kwargs["environment"] is None


# ── validate-subscription (OAuth2) ──


class TestValidateSubscriptionOAuth:
    """POST /v1/subscriptions/validate-subscription."""

    def test_validate_success(self, app_with_tenant_admin, gateway_key_headers):
        """Returns valid subscription info for active subscription."""
        sub = _mock_subscription(oauth_client_id="kc-client-123", api_id="api-weather")
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_oauth_client_and_api = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.post(
                "/v1/subscriptions/validate-subscription",
                headers=gateway_key_headers,
                json={"oauth_client_id": "kc-client-123", "api_id": "api-weather"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["valid"] is True
        assert data["subscription_id"] == str(sub.id)
        assert data["api_id"] == "api-weather"

    def test_validate_not_found(self, app_with_tenant_admin, gateway_key_headers):
        """Returns 404 when no active subscription exists."""
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_oauth_client_and_api = AsyncMock(return_value=None)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.post(
                "/v1/subscriptions/validate-subscription",
                headers=gateway_key_headers,
                json={"oauth_client_id": "unknown-client", "api_id": "api-weather"},
            )

        assert resp.status_code == 404
        assert "No active subscription" in resp.json()["detail"]

    def test_validate_expired(self, app_with_tenant_admin, gateway_key_headers):
        """Returns 403 when subscription is expired."""
        sub = _mock_subscription(
            oauth_client_id="kc-client-123",
            api_id="api-weather",
            expires_at=datetime.utcnow() - timedelta(hours=1),
        )
        mock_sub_repo = MagicMock()
        mock_sub_repo.get_by_oauth_client_and_api = AsyncMock(return_value=sub)

        with patch(SUB_REPO_PATH, return_value=mock_sub_repo), TestClient(app_with_tenant_admin) as client:
            resp = client.post(
                "/v1/subscriptions/validate-subscription",
                headers=gateway_key_headers,
                json={"oauth_client_id": "kc-client-123", "api_id": "api-weather"},
            )

        assert resp.status_code == 403
        assert "expired" in resp.json()["detail"].lower()
