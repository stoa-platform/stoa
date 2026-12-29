"""
Pytest configuration and fixtures for Control Plane API tests.

CAB-839: Enhanced fixtures for router testing with 80% coverage target.
"""

# ruff: noqa: E402,I001,UP006,UP035,UP042,UP045,DTZ011

# Register integration test fixtures (conftest_integration.py)
pytest_plugins = ["tests.conftest_integration"]

# IMPORTANT: Fix sys.path to ensure control-plane-api's src is found first
# This is needed because mcp-gateway is installed as editable and adds its path
import sys
from pathlib import Path

_THIS_DIR = Path(__file__).parent
_PROJECT_ROOT = _THIS_DIR.parent

# Insert at the beginning of sys.path
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# Remove any cached 'src' modules to force reload from the correct path
_modules_to_remove = [key for key in sys.modules if key == "src" or key.startswith("src.")]
for mod in _modules_to_remove:
    del sys.modules[mod]

# ============== Mock External Services Before App Import ==============
# This prevents connection attempts to Kafka, GitLab, Keycloak, etc. during testing
from unittest.mock import AsyncMock, MagicMock, patch
import os

from cryptography.fernet import Fernet

# Set environment variables to disable workers before any imports
os.environ["ENABLE_SNAPSHOT_CONSUMER"] = "false"
# CAB-2085: master gate that disables every Kafka-backed consumer during tests.
# Keeps the FastAPI lifespan from spawning threads that try to reach the broker.
os.environ["STOA_ENABLE_KAFKA_CONSUMERS"] = "false"

# Explicit Git provider config for test determinism (CAB-1890 dual-provider).
# Tests that need GIT_PROVIDER=github override this via monkeypatch.setenv().
#
# CAB-1889 CP-2 H-2: the test suite runs under `ENVIRONMENT=production`
# by default (that is the Settings field default, and nothing in pytest
# config or in this conftest overrides it). These three env vars exist
# so `_hydrate_and_validate_git` finds a coherent gitlab config at import
# time; without them, `from src.config import Settings` would crash the
# whole test collection.
os.environ.setdefault("GIT_PROVIDER", "gitlab")
os.environ.setdefault("GITLAB_TOKEN", "test-token")
os.environ.setdefault("GITLAB_PROJECT_ID", "1")
# Same reason: production refuses to start while these are unset.
os.environ.setdefault("INTERNAL_AUDIT_HMAC_SECRET", "test-value")
os.environ.setdefault("BACKEND_ENCRYPTION_KEY", Fernet.generate_key().decode())

# Create mock services that will be patched into src.main
_mock_kafka_service = MagicMock()
_mock_kafka_service.connect = AsyncMock()
_mock_kafka_service.disconnect = AsyncMock()
_mock_kafka_service.publish = AsyncMock()
_mock_kafka_service.emit_audit_event = AsyncMock()

_mock_git_service = MagicMock()
_mock_git_service.connect = AsyncMock()
_mock_git_service.disconnect = AsyncMock()
_mock_git_service._project = None
_mock_git_service.get_tenant = AsyncMock(return_value=None)
_mock_git_service.list_apis = AsyncMock(return_value=[])

_mock_keycloak_service = MagicMock()
_mock_keycloak_service.connect = AsyncMock()
_mock_keycloak_service.disconnect = AsyncMock()

_mock_gateway_service = MagicMock()
_mock_gateway_service.connect = AsyncMock()
_mock_gateway_service.disconnect = AsyncMock()

_mock_argocd_service = MagicMock()
_mock_argocd_service.connect = AsyncMock()
_mock_argocd_service.disconnect = AsyncMock()

_mock_metrics_service = MagicMock()
_mock_metrics_service.connect = AsyncMock()
_mock_metrics_service.disconnect = AsyncMock()

# Import src.main explicitly before patching (fixes AttributeError in CI)
# This ensures the submodule is properly loaded before patch() tries to access it
import src.main as _main_module

# Patch services in the main module where they're imported and used
# Using patch.object() instead of string-based patching for reliability
patch.object(_main_module, "kafka_service", _mock_kafka_service).start()
patch.object(_main_module, "git_service", _mock_git_service).start()
patch.object(_main_module, "keycloak_service", _mock_keycloak_service).start()
patch.object(_main_module, "gateway_service", _mock_gateway_service).start()
patch.object(_main_module, "argocd_service", _mock_argocd_service).start()
patch.object(_main_module, "metrics_service", _mock_metrics_service).start()

# Also patch at service module level for routers that import directly
patch("src.services.kafka_service.kafka_service", _mock_kafka_service).start()
patch("src.services.git_service.git_service", _mock_git_service).start()
patch("src.services.keycloak_service.keycloak_service", _mock_keycloak_service).start()
patch("src.services.metrics_service.metrics_service", _mock_metrics_service).start()

# Bridge DI with module-level patches (CAB-1889 git_provider migration).
# Routers use Depends(get_git_provider), tests patch module-level git_service.
# DI override delegates to the router's patchable module attribute so both paths work.
from src.services.git_provider import get_git_provider
from src.main import app as _app


def _git_di_bridge() -> object:
    """Return whichever router's git_service was most recently patched.

    Tests patch different routers (apis, git, deployments, etc.) — check the
    first one that differs from the original factory instance.
    """
    import src.routers.apis as _apis
    import src.routers.git as _git
    import src.routers.deployments as _deploy

    # Factory-created originals are GitProvider instances; mocks are MagicMock
    from unittest.mock import MagicMock

    for mod in (_apis, _git, _deploy):
        val = getattr(mod, "git_service", None)
        if val is not None and isinstance(val, MagicMock):
            return val
    return getattr(_apis, "git_service", _mock_git_service)


_app.dependency_overrides[get_git_provider] = _git_di_bridge

# Patch OpenSearch setup
patch.object(_main_module, "setup_opensearch", AsyncMock()).start()

# Patch error snapshots
patch.object(_main_module, "connect_error_snapshots", AsyncMock(return_value=None)).start()
patch.object(_main_module, "add_error_snapshot_middleware", MagicMock()).start()

# ============== Auto-Skip Integration Tests Without Infra (CAB-1939) ==============
# Tests marked @pytest.mark.integration require a PostgreSQL database.
# Skip them automatically when DATABASE_URL is not set (local dev without DB).
# This complements conftest_integration.py's integration_db fixture (which only
# skips tests that explicitly use the fixture, not all @integration-marked tests).


def pytest_collection_modifyitems(config, items):  # noqa: ARG001, RUF100
    """Skip @pytest.mark.integration tests when DATABASE_URL is absent."""
    if os.environ.get("DATABASE_URL"):
        return
    skip_integration = pytest.mark.skip(reason="DATABASE_URL not set — skipping integration test")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip_integration)


# ============== Disable PII Masking in Tests ==============
# PIIMaskingMiddleware._mask_query_string corrupts UUIDs and datetime query params
# e.g. uuid "af85fcc7-..." → "af85****fcc7-..." causing 422 validation errors.
# Disable at class level so all instances (including freshly created ones) are affected.
from src.middleware.pii_masking import PIIMaskingMiddleware

_ORIGINAL_MASK_QUERY_STRING = PIIMaskingMiddleware._mask_query_string
PIIMaskingMiddleware._mask_query_string = lambda _self, qs: qs

from collections.abc import AsyncGenerator, Generator
from datetime import datetime
from enum import Enum
from typing import Any, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel


# ============== Mock User Model ==============
# Define User locally to avoid import conflicts with mcp-gateway
class User(BaseModel):
    """Mock User model matching src.auth.dependencies.User"""

    id: str
    email: str
    username: str
    roles: List[str]
    tenant_id: Optional[str] = None


# ============== Mock SubscriptionStatus Enum ==============
class SubscriptionStatus(str, Enum):
    """Mock SubscriptionStatus for fixtures - mirrors src.models.subscription.SubscriptionStatus"""

    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REVOKED = "revoked"
    EXPIRED = "expired"


# ============== Session & Backend Fixtures ==============


@pytest.fixture
def anyio_backend() -> str:
    """Use asyncio backend for anyio."""
    return "asyncio"


@pytest.fixture(autouse=True)
def _keep_tests_off_the_audit_table() -> Generator[None, None, None]:
    """AuditMiddleware writes every mutation to DATABASE_URL. Tests of that write restore it."""
    with patch("src.opensearch.audit_middleware.AuditMiddleware._write_pg_audit", AsyncMock()):
        yield


# ============== User Fixtures (RBAC Testing) ==============


@pytest.fixture
def mock_user_cpi_admin():
    """Mock CPI Admin user with full platform access."""
    return User(
        id="admin-user-id",
        email="admin@gostoa.dev",
        username="cpi-admin",
        roles=["cpi-admin"],
        tenant_id=None,
    )


@pytest.fixture
def mock_user_tenant_admin():
    """Mock Tenant Admin user for tenant 'acme'."""
    return User(
        id="tenant-admin-user-id",
        email="admin@acme.com",
        username="tenant-admin",
        roles=["tenant-admin"],
        tenant_id="acme",
    )


@pytest.fixture
def mock_user_viewer():
    """Mock Viewer user with read-only access."""
    return User(
        id="viewer-user-id",
        email="viewer@acme.com",
        username="viewer",
        roles=["viewer"],
        tenant_id="acme",
    )


@pytest.fixture
def mock_user_other_tenant():
    """Mock user from a different tenant (for isolation tests)."""
    return User(
        id="other-tenant-user-id",
        email="user@other-tenant.com",
        username="other-user",
        roles=["tenant-admin"],
        tenant_id="other-tenant",
    )


@pytest.fixture
def mock_user_no_tenant():
    """Mock user without tenant assignment."""
    return User(
        id="no-tenant-user-id",
        email="orphan@example.com",
        username="orphan-user",
        roles=["viewer"],
        tenant_id=None,
    )


# ============== Legacy Token Fixtures ==============


@pytest.fixture
def mock_keycloak_token() -> dict[str, Any]:
    """Mock Keycloak token payload."""
    return {
        "sub": "test-user-id",
        "email": "test@gostoa.dev",
        "preferred_username": "test-user",
        "realm_access": {"roles": ["cpi-admin"]},
        "resource_access": {},
        "scope": "openid profile email stoa:admin stoa:write stoa:read",
        "tenant_id": "test-tenant",
    }


@pytest.fixture
def auth_headers(mock_keycloak_token: dict[str, Any]) -> dict[str, str]:
    """Generate authorization headers with mock token."""
    return {"Authorization": "Bearer mock-token-for-testing"}


# ============== Database Mock Fixtures ==============


@pytest.fixture
def mock_db_session():
    """Create a mock AsyncSession for database operations."""
    from sqlalchemy.ext.asyncio import AsyncSession

    session = AsyncMock(spec=AsyncSession)
    # return_value must be MagicMock (not AsyncMock) so that chained
    # attribute access like result.scalar_one_or_none() returns a MagicMock
    # instead of a coroutine.  We further configure scalar_one_or_none to
    # return None by default so endpoints that do optional DB lookups (e.g.
    # TenantRepository.get_by_id for trial-limit checks) gracefully skip.
    _exec_result = MagicMock()
    _exec_result.scalar_one_or_none.return_value = None
    _exec_result.scalars.return_value.first.return_value = None
    session.add = MagicMock()
    session.close = AsyncMock()
    session.commit = AsyncMock()
    session.delete = AsyncMock()
    session.execute = AsyncMock(return_value=_exec_result)
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
    session.rollback = AsyncMock()
    session.scalar = AsyncMock(return_value=None)
    return session


# ============== Sample Data Fixtures ==============


@pytest.fixture
def sample_subscription_id():
    """Generate a consistent subscription ID for tests."""
    return uuid4()


@pytest.fixture
def sample_subscription_data(sample_subscription_id):
    """Sample subscription data for testing."""
    return {
        "id": sample_subscription_id,
        "application_id": "00000000-0000-4000-8000-000000000001",
        "application_name": "Test Application",
        "subscriber_id": "tenant-admin-user-id",
        "subscriber_email": "admin@acme.com",
        "api_id": "api-weather-456",
        "api_name": "Weather API",
        "api_version": "1.0",
        "tenant_id": "acme",
        "plan_id": "basic",
        "plan_name": "Basic Plan",
        "api_key_hash": "hashed_key_test_123",
        "api_key_prefix": "stoa_sk_tes",
        "status": SubscriptionStatus.PENDING,
        "status_reason": None,
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow(),
        "approved_at": None,
        "expires_at": None,
        "revoked_at": None,
        "approved_by": None,
        "revoked_by": None,
        "rejected_by": None,
        "rejected_at": None,
        "previous_api_key_hash": None,
        "previous_key_expires_at": None,
        "last_rotated_at": None,
        "rotation_count": 0,
        # OAuth2 client credentials (CAB-1458)
        "oauth_client_id": None,
        # Gateway provisioning (CAB-800)
        "provisioning_status": "none",
        "gateway_app_id": None,
        "provisioning_error": None,
        "provisioned_at": None,
    }


@pytest.fixture
def sample_contract_id():
    """Generate a consistent contract ID for tests."""
    return uuid4()


@pytest.fixture
def sample_contract_data(sample_contract_id):
    """Sample contract data for testing."""
    return {
        "id": sample_contract_id,
        "tenant_id": "acme",
        "name": "payment-service",
        "display_name": "Payment Service API",
        "description": "API for processing payments",
        "version": "1.0.0",
        "status": "draft",
        "openapi_spec_url": None,
        "schema_hash": None,
        "deprecated_at": None,
        "sunset_at": None,
        "replacement_contract_id": None,
        "deprecation_reason": None,
        "grace_period_days": None,
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow(),
        "created_by": "tenant-admin-user-id",
    }


@pytest.fixture
def sample_tenant_data():
    """Sample tenant data for GitOps responses."""
    return {
        "id": "acme",
        "name": "acme",
        "display_name": "ACME Corporation",
        "description": "Test tenant for unit tests",
        "owner_email": "admin@acme.com",
        "status": "active",
        "api_count": 2,
        "application_count": 1,
        "created_at": datetime.utcnow().isoformat() + "Z",
    }


# ============== Consumer & Plan Fixtures (CAB-1121) ==============


@pytest.fixture
def sample_consumer_id():
    """Generate a consistent consumer ID for tests."""
    return uuid4()


@pytest.fixture
def sample_consumer_data(sample_consumer_id):
    """Sample consumer data for testing."""
    return {
        "id": sample_consumer_id,
        "external_id": "partner-acme-001",
        "name": "ACME Corp",
        "email": "api@acme.com",
        "company": "ACME Corporation",
        "description": "Strategic API partner",
        "tenant_id": "acme",
        "keycloak_user_id": None,
        "keycloak_client_id": None,
        "status": "active",
        "consumer_metadata": None,
        "certificate_fingerprint": None,
        "certificate_fingerprint_previous": None,
        "certificate_subject_dn": None,
        "certificate_issuer_dn": None,
        "certificate_serial": None,
        "certificate_not_before": None,
        "certificate_not_after": None,
        "certificate_pem": None,
        "certificate_status": None,
        "previous_cert_expires_at": None,
        "last_rotated_at": None,
        "rotation_count": 0,
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow(),
        "created_by": "tenant-admin-user-id",
    }


@pytest.fixture
def sample_plan_id():
    """Generate a consistent plan ID for tests."""
    return uuid4()


@pytest.fixture
def sample_plan_data(sample_plan_id):
    """Sample plan data for testing."""
    return {
        "id": sample_plan_id,
        "slug": "gold",
        "name": "Gold Plan",
        "description": "High-volume plan for production",
        "tenant_id": "acme",
        "rate_limit_per_second": 100,
        "rate_limit_per_minute": 5000,
        "daily_request_limit": 1000000,
        "monthly_request_limit": 30000000,
        "burst_limit": 200,
        "requires_approval": True,
        "auto_approve_roles": None,
        "status": "active",
        "pricing_metadata": None,
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow(),
        "created_by": "tenant-admin-user-id",
    }


# ============== Quota Usage Fixtures (CAB-1121 Phase 4) ==============


@pytest.fixture
def sample_quota_usage_id():
    """Generate a consistent quota usage ID for tests."""
    return uuid4()


@pytest.fixture
def sample_quota_usage_data(sample_quota_usage_id, sample_consumer_id):
    """Sample quota usage data for testing."""
    from datetime import date

    today = date.today()
    return {
        "id": sample_quota_usage_id,
        "consumer_id": sample_consumer_id,
        "subscription_id": None,
        "tenant_id": "acme",
        "request_count_daily": 500,
        "request_count_monthly": 15000,
        "bandwidth_bytes_daily": 1048576,
        "bandwidth_bytes_monthly": 31457280,
        "period_start_daily": today,
        "period_start_monthly": today.replace(day=1),
        "last_reset_at": None,
        "updated_at": datetime.utcnow(),
    }


@pytest.fixture
def sample_quota_plan_data(sample_plan_id):
    """Sample plan data with quota limits for testing."""
    return {
        "id": sample_plan_id,
        "slug": "gold",
        "name": "Gold Plan",
        "tenant_id": "acme",
        "daily_request_limit": 1000,
        "monthly_request_limit": 30000,
        "rate_limit_per_second": 100,
        "rate_limit_per_minute": 5000,
        "burst_limit": 200,
        "status": "active",
    }


# ============== HTTPBearer Override Helper ==============


def _add_http_bearer_overrides(app):
    """Override router-local HTTPBearer security deps.

    Routers gateway, mcp_proxy, mcp_policy_proxy, platform define their own
    HTTPBearer() with auto_error=True.  This rejects TestClient requests
    (which carry no real token) before get_current_user fires.
    """
    from fastapi.security import HTTPAuthorizationCredentials

    from src.routers.gateway import security as gw_sec
    from src.routers.mcp_policy_proxy import security as mcp_pol_sec
    from src.routers.mcp_proxy import security as mcp_sec
    from src.routers.platform import security as plat_sec

    async def _fake():
        return HTTPAuthorizationCredentials(scheme="Bearer", credentials="mock-token")

    for sec in (gw_sec, mcp_sec, mcp_pol_sec, plat_sec):
        app.dependency_overrides[sec] = _fake


# ============== App & Client Fixtures ==============


@pytest.fixture
def app():
    """Get the FastAPI application instance."""
    from src.main import app

    return app


@pytest.fixture
def client(app) -> Generator[TestClient, None, None]:
    """Create a test client for synchronous tests."""
    with TestClient(app) as c:
        yield c


@pytest.fixture
def gateway_key_headers(monkeypatch) -> dict[str, str]:
    """Configure one gateway key and return the header that carries it."""
    from src.config import settings

    monkeypatch.setattr(settings, "GATEWAY_API_KEYS", "test-gateway-key")
    return {"X-Gateway-Key": "test-gateway-key"}


@pytest.fixture
async def async_client(app) -> AsyncGenerator[AsyncClient, None]:
    """Create an async test client."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


# ============== App with Dependency Overrides ==============


@pytest.fixture
def app_with_tenant_admin(app, mock_user_tenant_admin, mock_db_session):
    """App with tenant-admin auth and db overrides."""
    from src.auth.dependencies import get_current_user
    from src.database import get_db

    async def override_get_current_user():
        return mock_user_tenant_admin

    async def override_get_db():
        yield mock_db_session

    app.dependency_overrides[get_current_user] = override_get_current_user
    app.dependency_overrides[get_db] = override_get_db
    _add_http_bearer_overrides(app)

    yield app

    app.dependency_overrides.clear()


@pytest.fixture
def app_with_cpi_admin(app, mock_user_cpi_admin, mock_db_session):
    """App with cpi-admin auth and db overrides."""
    from src.auth.dependencies import get_current_user
    from src.database import get_db

    async def override_get_current_user():
        return mock_user_cpi_admin

    async def override_get_db():
        yield mock_db_session

    app.dependency_overrides[get_current_user] = override_get_current_user
    app.dependency_overrides[get_db] = override_get_db
    _add_http_bearer_overrides(app)

    yield app

    app.dependency_overrides.clear()


@pytest.fixture
def app_with_other_tenant(app, mock_user_other_tenant, mock_db_session):
    """App with other-tenant user auth for isolation tests."""
    from src.auth.dependencies import get_current_user
    from src.database import get_db

    async def override_get_current_user():
        return mock_user_other_tenant

    async def override_get_db():
        yield mock_db_session

    app.dependency_overrides[get_current_user] = override_get_current_user
    app.dependency_overrides[get_db] = override_get_db
    _add_http_bearer_overrides(app)

    yield app

    app.dependency_overrides.clear()


@pytest.fixture
def app_with_viewer(app, mock_user_viewer, mock_db_session):
    """App with viewer (read-only) auth and db overrides."""
    from src.auth.dependencies import get_current_user
    from src.database import get_db

    async def override_get_current_user():
        return mock_user_viewer

    async def override_get_db():
        yield mock_db_session

    app.dependency_overrides[get_current_user] = override_get_current_user
    app.dependency_overrides[get_db] = override_get_db
    _add_http_bearer_overrides(app)

    yield app

    app.dependency_overrides.clear()


@pytest.fixture
def client_as_viewer(app_with_viewer) -> Generator[TestClient, None, None]:
    """Test client authenticated as viewer (read-only)."""
    with TestClient(app_with_viewer) as c:
        yield c


@pytest.fixture
def app_with_no_tenant_user(app, mock_user_no_tenant, mock_db_session):
    """App with user that has no tenant assignment."""
    from src.auth.dependencies import get_current_user
    from src.database import get_db

    async def override_get_current_user():
        return mock_user_no_tenant

    async def override_get_db():
        yield mock_db_session

    app.dependency_overrides[get_current_user] = override_get_current_user
    app.dependency_overrides[get_db] = override_get_db
    _add_http_bearer_overrides(app)

    yield app

    app.dependency_overrides.clear()


@pytest.fixture
def client_as_tenant_admin(app_with_tenant_admin) -> Generator[TestClient, None, None]:
    """Test client authenticated as tenant-admin."""
    with TestClient(app_with_tenant_admin) as c:
        yield c


@pytest.fixture
def client_as_cpi_admin(app_with_cpi_admin) -> Generator[TestClient, None, None]:
    """Test client authenticated as cpi-admin."""
    with TestClient(app_with_cpi_admin) as c:
        yield c


@pytest.fixture
def client_as_other_tenant(app_with_other_tenant) -> Generator[TestClient, None, None]:
    """Test client authenticated as user from different tenant."""
    with TestClient(app_with_other_tenant) as c:
        yield c


@pytest.fixture
def client_as_no_tenant_user(app_with_no_tenant_user) -> Generator[TestClient, None, None]:
    """Test client authenticated as user without tenant."""
    with TestClient(app_with_no_tenant_user) as c:
        yield c


# ============== Autouse Reset Fixture ==============


@pytest.fixture(autouse=True)
def reset_app_overrides(app):
    """Ensure dependency overrides are cleared after each test."""
    yield
    app.dependency_overrides.clear()
