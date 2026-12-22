"""CAB-3304: read-only subscription decisions for Envoy."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dependencies import quota
from src.models.catalog import APICatalog
from src.models.consumer import Consumer, ConsumerStatus
from src.models.plan import Plan, PlanStatus
from src.models.quota_usage import QuotaUsage
from src.models.subscription import ProvisioningStatus, Subscription, SubscriptionStatus
from src.models.tenant import Tenant, TenantStatus
from src.repositories.catalog import CatalogRepository
from src.repositories.quota_usage import QuotaUsageRepository
from src.repositories.subscription import SubscriptionRepository
from src.repositories.tenant import TenantRepository
from src.routers.subscriptions import router
from src.schemas.subscription import EnvoyEntitlementsResponse
from src.services.envoy_entitlements import EnvoyEntitlementsService

NOW = datetime(2026, 1, 23, 23, 59, 59, tzinfo=UTC)
TODAY = NOW.date()
MONTH = TODAY.replace(day=1)
URL = "/v1/subscriptions/tenant/acme/envoy-entitlements"
API = "orders"


def subscription(index: int = 1, tenant: str = "acme", api: str = API) -> Subscription:
    return Subscription(
        id=UUID(int=index),
        tenant_id=tenant,
        api_id=api,
        api_name=api,
        api_version="1",
        application_id=f"app-{index}",
        application_name="Orders",
        subscriber_id="subscriber",
        subscriber_email="subscriber@example.invalid",
        status=SubscriptionStatus.ACTIVE,
        environment="prod",
        plan_name="unverified",
        provisioning_status=ProvisioningStatus.FAILED,
    )


def plan(tenant: str = "acme", name: str = "Gold") -> Plan:
    return Plan(
        id=uuid4(),
        tenant_id=tenant,
        slug=name.lower(),
        name=name,
        status=PlanStatus.ACTIVE,
        daily_request_limit=10,
        monthly_request_limit=100,
    )


def consumer(tenant: str = "acme") -> Consumer:
    return Consumer(
        id=uuid4(),
        tenant_id=tenant,
        external_id="client",
        name="Client",
        email="client@example.invalid",
        status=ConsumerStatus.ACTIVE,
    )


def usage(owner: Consumer, day: date = TODAY, daily: int = 3, monthly: int = 46) -> QuotaUsage:
    return QuotaUsage(
        tenant_id=owner.tenant_id,
        consumer_id=owner.id,
        period_start_daily=day,
        period_start_monthly=day.replace(day=1),
        request_count_daily=daily,
        request_count_monthly=monthly,
    )


class Case:
    """Mock resource lookups while keeping the quota row interpretation real."""

    def __init__(self, db: AsyncMock, patch: pytest.MonkeyPatch) -> None:
        self.db = db
        self.service = EnvoyEntitlementsService(db)
        self.plan = plan()
        self.owner = consumer()
        self.sub = subscription()
        self.sub.consumer_id = self.owner.id
        self.sub.plan_id = str(self.plan.id)
        self.row = usage(self.owner)
        db.execute.return_value.all.return_value = [self.row]
        self.tenant = AsyncMock(return_value=Tenant(id="acme", status=TenantStatus.ACTIVE))
        self.api = AsyncMock(return_value=APICatalog(tenant_id="acme", api_id=API))
        self.subs = AsyncMock(return_value=[self.sub])
        self.plans = AsyncMock(return_value={self.plan.id: self.plan})
        self.consumers = AsyncMock(return_value={self.owner.id: self.owner})
        patch.setattr(TenantRepository, "get_by_id", self.tenant)
        patch.setattr(CatalogRepository, "get_api_by_id", self.api)
        patch.setattr(SubscriptionRepository, "list_for_entitlements", self.subs)
        patch.setattr(SubscriptionRepository, "get_entitlement_plans", self.plans)
        patch.setattr(SubscriptionRepository, "get_entitlement_consumers", self.consumers)

    async def resolve(self, now: datetime = NOW) -> EnvoyEntitlementsResponse:
        return await self.service.resolve("acme", API, now=now)


@pytest.fixture
def case(mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch) -> Case:
    return Case(mock_db_session, monkeypatch)


async def test_regression_cab3304_active_entitlement(case: Case) -> None:
    result = await case.resolve()
    case.api.assert_awaited_once_with("acme", API)
    case.subs.assert_awaited_once_with("acme", API)
    assert result.allowed and result.reason == "allowed"
    assert result.tenant_id == "acme" and result.api_id == API
    assert result.model_dump(mode="json")["entitlements"] == [
        {
            "subscription_id": str(case.sub.id),
            "application_id": "app-1",
            "environment": "prod",
            "consumer_id": str(case.owner.id),
            "plan_id": str(case.plan.id),
            "plan_name": "Gold",
            "status": "active",
            "expires_at": None,
            "allowed": True,
            "reason": "allowed",
            "quota": {
                "daily_request_limit": 10,
                "monthly_request_limit": 100,
                "request_count_daily": 3,
                "request_count_monthly": 46,
                "remaining_daily": 7,
                "remaining_monthly": 54,
                "period_start_daily": "2026-01-23",
                "period_start_monthly": "2026-01-01",
            },
        }
    ]


@pytest.mark.parametrize("status", ["pending", "suspended", "revoked", "expired", "rejected"])
async def test_regression_cab3304_subscription_status(case: Case, status: str) -> None:
    case.sub.status = SubscriptionStatus(status)
    case.sub.expires_at = NOW
    result = await case.resolve()
    item = result.entitlements[0]
    assert not result.allowed and not item.allowed and item.quota is None
    assert result.reason == item.reason == f"subscription_{status}"


@pytest.mark.parametrize("seconds", [-1, 0, 1, None])
@pytest.mark.parametrize("naive", [True, False])
async def test_regression_cab3304_expiration_and_revocation(case: Case, seconds: int | None, naive: bool) -> None:
    if seconds is not None:
        expiry = NOW + timedelta(seconds=seconds)
        case.sub.expires_at = expiry.replace(tzinfo=None) if naive else expiry
    result = await case.resolve()
    assert result.reason == ("allowed" if seconds is None or seconds > 0 else "subscription_expired")
    case.sub.revoked_at = NOW
    assert (await case.resolve()).reason == "subscription_revoked"


@pytest.mark.parametrize("missing", ["tenant", "api"])
async def test_regression_cab3304_resource_not_found(case: Case, missing: str) -> None:
    getattr(case, missing).return_value = None
    result = await case.resolve()
    assert not result.allowed and not result.entitlements and result.reason == "resource_not_found"
    if missing == "tenant":
        case.api.assert_not_awaited()
    case.subs.assert_not_awaited()


@pytest.mark.parametrize("status", list(TenantStatus))
async def test_regression_cab3304_inactive_or_empty(case: Case, status: TenantStatus) -> None:
    case.tenant.return_value.status = status
    case.subs.return_value = []
    result = await case.resolve()
    assert not result.allowed and not result.entitlements
    assert result.reason == ("no_subscription" if status == TenantStatus.ACTIVE else "tenant_inactive")
    case.plans.assert_not_awaited()


@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ("implicit", "allowed"),
        ("unlimited", "allowed"),
        ("empty", "plan_unavailable"),
        ("malformed", "plan_unavailable"),
        ("missing", "plan_unavailable"),
        ("archived", "plan_unavailable"),
        ("blocked", "consumer_unavailable"),
        ("unknown", "consumer_unavailable"),
        ("required", "consumer_unavailable"),
        ("implicit_blocked", "consumer_unavailable"),
    ],
)
async def test_regression_cab3304_plan_and_consumer_resolution(case: Case, scenario: str, reason: str) -> None:
    if scenario in {"implicit", "implicit_blocked"}:
        case.sub.plan_id = None
    if scenario in {"implicit", "unlimited", "required"}:
        case.sub.consumer_id = None
    if scenario == "unlimited":
        case.plan.daily_request_limit, case.plan.monthly_request_limit = None, 0
    if scenario in {"empty", "malformed", "missing"}:
        case.sub.plan_id = {"empty": "", "malformed": case.plan.name, "missing": str(uuid4())}[scenario]
    if scenario == "archived":
        case.plan.status = PlanStatus.ARCHIVED
    if scenario in {"blocked", "implicit_blocked"}:
        case.owner.status = ConsumerStatus.BLOCKED
    if scenario == "unknown":
        case.sub.consumer_id = uuid4()
    result = await case.resolve()
    item = result.entitlements[0]
    assert result.reason == item.reason == reason
    assert result.allowed == item.allowed == (reason == "allowed")
    if scenario in {"implicit", "empty", "malformed", "missing"}:
        assert item.plan_id is None and item.plan_name is None
    if scenario == "unknown":
        assert item.consumer_id is None and item.quota is None
    case.db.execute.assert_not_awaited()


@pytest.mark.parametrize(
    ("daily", "monthly", "reason"),
    [
        (9, 99, "allowed"),
        (10, 99, "daily_quota_exceeded"),
        (11, 99, "daily_quota_exceeded"),
        (9, 100, "monthly_quota_exceeded"),
        (9, 101, "monthly_quota_exceeded"),
        (10, 101, "daily_quota_exceeded"),
    ],
)
async def test_regression_cab3304_quota_thresholds(case: Case, daily: int, monthly: int, reason: str) -> None:
    case.row.request_count_daily, case.row.request_count_monthly = daily, monthly
    result = await case.resolve()
    state = result.entitlements[0].quota
    assert result.reason == reason and result.allowed == (reason == "allowed")
    assert state and (state.remaining_daily, state.remaining_monthly) == (max(0, 10 - daily), max(0, 100 - monthly))
    case.plan.daily_request_limit, case.plan.monthly_request_limit = 0, None
    unlimited = await case.resolve()
    state = unlimited.entitlements[0].quota
    assert unlimited.allowed and state and state.remaining_daily is None and state.remaining_monthly is None


async def test_regression_cab3304_utc_rollover(case: Case) -> None:
    before = (await case.resolve()).entitlements[0].quota
    after = (await case.resolve(NOW + timedelta(seconds=1))).entitlements[0].quota
    assert before and after and before.request_count_daily == 3 and after.request_count_daily == 0
    assert before.request_count_monthly == after.request_count_monthly == 46
    case.db.execute.return_value.all.return_value = []
    fresh = (await case.resolve(datetime(2026, 2, 1, tzinfo=UTC))).entitlements[0].quota
    assert fresh and fresh.request_count_daily == fresh.request_count_monthly == 0
    assert fresh.period_start_daily == fresh.period_start_monthly == date(2026, 2, 1)


async def test_regression_cab3304_shared_usage_after_midnight(case: Case) -> None:
    """The same monthly carry-over can exhaust one application's plan but leave another eligible."""
    smaller = plan(name="Small")
    smaller.monthly_request_limit = case.row.request_count_monthly
    case.plans.return_value[smaller.id] = smaller
    second = subscription(2)
    second.consumer_id, second.plan_id = case.owner.id, str(smaller.id)
    second.environment = "test"
    case.subs.return_value = [second, case.sub]

    result = await case.resolve(NOW + timedelta(seconds=1))
    first, denied = result.entitlements
    assert result.allowed and result.reason == "allowed"
    assert first.allowed and (first.application_id, first.environment) == ("app-1", "prod")
    assert not denied.allowed and (denied.application_id, denied.environment) == ("app-2", "test")
    assert denied.reason == "monthly_quota_exceeded"
    assert first.quota and denied.quota
    assert first.quota.request_count_daily == denied.quota.request_count_daily == 0
    assert first.quota.request_count_monthly == denied.quota.request_count_monthly == 46
    assert (first.quota.remaining_monthly, denied.quota.remaining_monthly) == (54, 0)
    case.db.execute.assert_awaited_once()


async def test_regression_cab3304_deterministic_aggregation(case: Case) -> None:
    rows = [subscription(i) for i in range(1, 23)]
    for row in rows:
        row.consumer_id, row.plan_id = case.owner.id, str(case.plan.id)
        row.environment = "test"
        row.status = SubscriptionStatus.SUSPENDED
    rows[0].status = SubscriptionStatus.PENDING
    rows[-1].status, rows[-1].environment = SubscriptionStatus.ACTIVE, "prod"
    case.subs.return_value = rows[::-1]
    result = await case.resolve()
    case.plans.assert_awaited_once_with("acme", {case.plan.id})
    case.consumers.assert_awaited_once_with("acme", {case.owner.id})
    case.db.execute.assert_awaited_once()
    assert [item.subscription_id for item in result.entitlements] == [row.id for row in rows]
    assert result.allowed and [(e.application_id, e.environment) for e in result.entitlements if e.allowed] == [
        ("app-22", "prod")
    ]
    case.subs.return_value = rows
    assert result.model_dump_json() == (await case.resolve()).model_dump_json()
    rows.pop()
    assert (await case.resolve()).reason == "no_eligible_subscription"
    rows.pop(0)
    assert (await case.resolve()).reason == "subscription_suspended"


async def test_regression_cab3304_no_mutating_calls(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    mutation = AsyncMock(side_effect=AssertionError("unexpected quota mutation"))
    for name in ("get_or_create", "increment", "reset"):
        monkeypatch.setattr(QuotaUsageRepository, name, mutation)
    monkeypatch.setattr(quota, "check_quota", mutation)
    await case.resolve()
    case.db.execute.return_value.all.return_value = []
    await case.resolve()
    mutation.assert_not_called()
    case.db.add.assert_not_called()
    case.db.flush.assert_not_called()


@pytest.mark.parametrize("field", ["request_count_daily", "request_count_monthly", "period_start_monthly"])
async def test_regression_cab3304_inconsistent_usage(case: Case, field: str) -> None:
    setattr(case.row, field, TODAY if field == "period_start_monthly" else -1)
    result = await case.resolve()
    assert not result.allowed and result.reason == "quota_unavailable" and result.entitlements[0].quota is None
    case.subs.return_value.append(subscription(2))
    result = await case.resolve()
    assert result.allowed and result.entitlements[0].reason == "quota_unavailable"


# HTTP authorization, error mapping and public contract.


@pytest.mark.parametrize("target", ["acme", "missing"])
def test_regression_cab3304_foreign_tenant_before_read(
    case: Case, client_as_other_tenant: TestClient, target: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolve = AsyncMock()
    monkeypatch.setattr(EnvoyEntitlementsService, "resolve", resolve)
    response = client_as_other_tenant.get(
        URL.replace("acme", target), params={"api_id": API}, headers={"X-Tenant-ID": target}
    )
    assert response.status_code == 403
    resolve.assert_not_called()
    case.tenant.assert_not_awaited()
    case.db.execute.assert_not_awaited()


@pytest.mark.parametrize(
    ("identity", "expected"),
    [
        ("tenant_admin", 200),
        ("cpi_admin", 200),
        ("viewer", 403),
        ("devops", 403),
        ("no_tenant_user", 403),
        ("anonymous", 401),
        ("invalid", 401),
    ],
)
def test_regression_cab3304_identity_matrix(
    case: Case, request: pytest.FixtureRequest, identity: str, expected: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    case.db.execute.return_value.all.return_value = []
    headers = {}
    if identity in {"anonymous", "invalid"}:
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        if identity == "invalid":
            monkeypatch.setattr("src.auth.dependencies.get_keycloak_public_key", AsyncMock(return_value="unused"))
            headers["Authorization"] = "Bearer malformed"
    else:
        if identity == "devops":
            request.getfixturevalue("mock_user_viewer").roles = ["devops"]
            identity = "viewer"
        client = request.getfixturevalue(f"client_as_{identity}")
    response = client.get(URL, params={"api_id": API}, headers=headers)
    assert response.status_code == expected
    if expected == 200:
        assert response.json()["allowed"] is True
        case.tenant.assert_awaited_once_with("acme")
    else:
        case.tenant.assert_not_awaited()


@pytest.mark.parametrize("api", [None, "", "   ", "a" * 256, "a" * 255])
def test_regression_cab3304_request_validation(case: Case, client_as_cpi_admin: TestClient, api: str | None) -> None:
    case.api.return_value = None
    assert client_as_cpi_admin.get(URL.replace("acme", "%20"), params={"api_id": API}).status_code == 422
    response = client_as_cpi_admin.get(URL, params={} if api is None else {"api_id": api})
    if api and len(api) == 255:
        assert response.status_code == 200 and response.json()["reason"] == "resource_not_found"
    else:
        assert response.status_code == 422
        case.tenant.assert_not_awaited()


@pytest.mark.parametrize("read", ["tenant", "api", "subs", "plans", "consumers", "usage"])
def test_regression_cab3304_resolution_unavailable(case: Case, client_as_tenant_admin: TestClient, read: str) -> None:
    failing = case.db.execute if read == "usage" else getattr(case, read)
    failing.side_effect = RuntimeError("internal query details")
    response = client_as_tenant_admin.get(URL, params={"api_id": API})
    assert response.status_code == 503
    assert response.json() == {
        "tenant_id": "acme",
        "api_id": API,
        "allowed": False,
        "reason": "resolution_unavailable",
        "entitlements": [],
    }


def test_regression_cab3304_internal_route_contract(
    case: Case, client_as_tenant_admin: TestClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    case.sub.status = SubscriptionStatus.SUSPENDED
    response = client_as_tenant_admin.get(URL, params={"api_id": API})
    assert response.status_code == 200 and response.json()["reason"] == "subscription_suspended"
    assert not any("envoy-entitlements" in path for path in app.openapi()["paths"])
    resolve = AsyncMock(return_value=EnvoyEntitlementsResponse.model_validate(response.json()))
    monkeypatch.setattr(EnvoyEntitlementsService, "resolve", resolve)
    client_as_tenant_admin.get(URL, params={"api_id": API, "now": "2020-01-01T00:00:00Z"})
    resolve.assert_awaited_once_with("acme", API)


def test_regression_cab3304_public_subscription_contract(app: FastAPI) -> None:
    snapshot = json.loads((Path(__file__).parents[1] / "openapi-snapshot.json").read_text())
    actual = app.openapi()
    for path, methods in snapshot["paths"].items():
        if not path.startswith("/v1/subscriptions"):
            continue
        assert set(actual["paths"][path]) == set(methods)
        for method, operation in methods.items():
            current = actual["paths"][path][method]
            assert current["responses"].keys() == operation["responses"].keys()
            expected = [(p["name"], p["in"], p["required"]) for p in operation.get("parameters", [])]
            # The snapshot predates require_gateway_key on both validation routes.
            if method == "post" and path in {
                "/v1/subscriptions/validate-key",
                "/v1/subscriptions/validate-subscription",
            }:
                gateway_header = ("X-Gateway-Key", "header", False)
                if gateway_header not in expected:
                    expected.append(gateway_header)
            assert [(p["name"], p["in"], p["required"]) for p in current.get("parameters", [])] == expected
    schemas = actual["components"]["schemas"]
    for name in (
        "SubscriptionCreate",
        "SubscriptionResponse",
        "SubscriptionListResponse",
        "SubscriptionValidateOAuthRequest",
        "SubscriptionValidateOAuthResponse",
    ):
        assert schemas[name]["properties"].keys() == snapshot["components"]["schemas"][name]["properties"].keys()
    assert "EnvoyEntitlementsResponse" not in schemas


# PostgreSQL exercises the real predicates, ordering, window function and SQL side effects.


def catalog_entry(tenant: str, api: str = API) -> APICatalog:
    return APICatalog(tenant_id=tenant, api_id=api, api_name=api, api_metadata={})


@pytest.fixture
async def seeded(integration_db: AsyncSession) -> AsyncSession:
    for index, tenant in enumerate(("acme", "other"), start=1):
        owner = consumer(tenant)
        tier = plan(tenant, f"Plan-{tenant}")
        sub = subscription(index, tenant)
        sub.consumer_id, sub.plan_id = owner.id, str(tier.id)
        integration_db.add_all([Tenant(id=tenant, name=tenant), catalog_entry(tenant), owner, tier, sub])
        await integration_db.flush()
        counter = usage(owner, daily=index, monthly=index * 10)
        counter.subscription_id = sub.id
        integration_db.add(counter)
    await integration_db.flush()
    return integration_db


@pytest.mark.integration
async def test_regression_cab3304_catalog_scope(seeded: AsyncSession) -> None:
    deleted = catalog_entry("acme", "deleted")
    deleted.deleted_at = NOW
    seeded.add_all([deleted, catalog_entry("other", "foreign")])
    await seeded.flush()
    service = EnvoyEntitlementsService(seeded)
    for api in ("deleted", "foreign", "absent", str(deleted.id)):
        result = await service.resolve("acme", api, NOW)
        assert not result.allowed and result.reason == "resource_not_found" and not result.entitlements


@pytest.mark.integration
async def test_regression_cab3304_tenant_isolation(seeded: AsyncSession) -> None:
    service = EnvoyEntitlementsService(seeded)
    for index, tenant in enumerate(("acme", "other"), start=1):
        result = await service.resolve(tenant, API, NOW)
        (item,) = result.entitlements
        assert item.subscription_id == UUID(int=index)
        assert item.plan_name == f"Plan-{tenant}"
        assert item.quota and (item.quota.request_count_daily, item.quota.request_count_monthly) == (index, index * 10)


@pytest.mark.integration
async def test_regression_cab3304_scoped_references(seeded: AsyncSession) -> None:
    foreign = await seeded.get(Subscription, UUID(int=2))
    bad_plan, bad_consumer = subscription(3), subscription(4)
    bad_plan.plan_id, bad_consumer.consumer_id = foreign.plan_id, foreign.consumer_id
    seeded.add_all([bad_plan, bad_consumer])
    await seeded.flush()
    result = await EnvoyEntitlementsService(seeded).resolve("acme", API, NOW)
    local, missing_plan, missing_consumer = result.entitlements
    assert local.allowed and result.allowed
    assert missing_plan.reason == "plan_unavailable" and missing_consumer.reason == "consumer_unavailable"
    assert missing_consumer.quota is None
    assert foreign.plan_id not in result.model_dump_json()
    assert str(foreign.consumer_id) not in result.model_dump_json()


@pytest.mark.integration
async def test_regression_cab3304_latest_monthly_usage(integration_db: AsyncSession) -> None:
    owner = consumer()
    integration_db.add(owner)
    await integration_db.flush()
    wrong_tenant = usage(owner, TODAY + timedelta(days=1), 9, 64)
    wrong_tenant.tenant_id = "other"
    integration_db.add_all(
        [
            usage(owner, MONTH - timedelta(days=1), 9, 90),
            usage(owner, TODAY - timedelta(days=1), 6, 60),
            usage(owner, TODAY, 2, 20),
            wrong_tenant,
            usage(owner, TODAY + timedelta(days=2), 5, 50),
        ]
    )
    await integration_db.flush()
    repo = QuotaUsageRepository(integration_db)
    for day, expected in [
        (MONTH, {}),
        (TODAY - timedelta(days=1), {owner.id: (6, 60)}),
        (TODAY, {owner.id: (2, 20)}),
        (TODAY + timedelta(days=1), {owner.id: (0, 20)}),
        (TODAY + timedelta(days=2), {owner.id: (5, 50)}),
        (date(2026, 2, 1), {}),
    ]:
        assert await repo.get_entitlement_usage("acme", {owner.id}, day) == expected
    corrupt = usage(owner, TODAY + timedelta(days=3))
    corrupt.period_start_monthly = TODAY
    integration_db.add(corrupt)
    await integration_db.flush()
    assert await repo.get_entitlement_usage("acme", {owner.id}, corrupt.period_start_daily) == {owner.id: None}


@pytest.mark.integration
async def test_regression_cab3304_shared_consumer_usage(seeded: AsyncSession) -> None:
    local = await seeded.get(Subscription, UUID(int=1))
    other_api = subscription(3, api="returns")
    tier = plan(name="Small")
    tier.monthly_request_limit = 10
    other_api.plan_id, other_api.consumer_id = str(tier.id), local.consumer_id
    seeded.add_all([catalog_entry("acme", "returns"), tier, other_api])
    await seeded.flush()
    service = EnvoyEntitlementsService(seeded)
    first = await service.resolve("acme", API, NOW)
    second = await service.resolve("acme", "returns", NOW)
    assert first.allowed and second.reason == "monthly_quota_exceeded"
    assert first.entitlements[0].quota and second.entitlements[0].quota
    assert first.entitlements[0].quota.request_count_monthly == second.entitlements[0].quota.request_count_monthly == 10
    assert first.entitlements[0].quota.remaining_monthly == 90
    assert second.entitlements[0].quota.remaining_monthly == 0


@pytest.mark.integration
async def test_regression_cab3304_unpaginated_selection(seeded: AsyncSession) -> None:
    first = await seeded.get(Subscription, UUID(int=1))
    first.status = SubscriptionStatus.SUSPENDED
    for index in range(24, 2, -1):
        sub = subscription(index)
        sub.plan_id, sub.consumer_id = first.plan_id, first.consumer_id
        if index != 24:
            sub.status = SubscriptionStatus.PENDING
        seeded.add(sub)
    await seeded.flush()
    rows = await SubscriptionRepository(seeded).list_for_entitlements("acme", API)
    assert [row.id.int for row in rows] == [1, *range(3, 25)]
    result = await EnvoyEntitlementsService(seeded).resolve("acme", API, NOW)
    assert result.allowed and len(result.entitlements) == 23
    assert [item.application_id for item in result.entitlements if item.allowed] == ["app-24"]


@pytest.mark.integration
async def test_regression_cab3304_read_only_resolution(seeded: AsyncSession) -> None:
    # The second application shares the plan and has its own empty usage history.
    local = await seeded.get(Subscription, UUID(int=1))
    owner = consumer()
    owner.external_id = "second-client"
    second = subscription(3)
    second.consumer_id, second.plan_id = owner.id, local.plan_id
    seeded.add_all([owner, second])
    await seeded.flush()

    async def snapshot() -> tuple:
        subscriptions = await seeded.execute(select(Subscription.__table__).order_by(Subscription.id))
        counters = await seeded.execute(select(QuotaUsage.__table__).order_by(QuotaUsage.id))
        return subscriptions.all(), counters.all()

    before = await snapshot()
    connection = (await seeded.connection()).sync_connection
    statements: list[str] = []

    def observe(conn: object, cursor: object, statement: str, *args: object) -> None:
        statements.append(statement.strip().split()[0].upper())

    event.listen(connection, "before_cursor_execute", observe)
    try:
        service = EnvoyEntitlementsService(seeded)
        for instant in (NOW, datetime(2026, 2, 1, tzinfo=UTC)):
            first = await service.resolve("acme", API, instant)
            assert first == await service.resolve("acme", API, instant)
            assert first.entitlements[1].quota is not None
            assert first.entitlements[1].quota.request_count_monthly == 0
            assert first.entitlements[0].quota is not None
            assert first.entitlements[0].quota.request_count_monthly == (10 if instant == NOW else 0)
        await seeded.flush()
    finally:
        event.remove(connection, "before_cursor_execute", observe)
    assert statements == ["SELECT"] * (4 * 6)
    assert await snapshot() == before
