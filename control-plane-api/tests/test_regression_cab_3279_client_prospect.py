"""CAB-3279 client demo boundaries."""

import csv
import io
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.loki_client import LokiClient
from src.services.metrics_service import MetricsService
from src.services.prospects_service import export_prospects_csv


@pytest.mark.unit
async def test_regression_rest_windows_and_loki_degradation(respx_mock):
    loki = LokiClient()
    loki._enabled = True
    prom = AsyncMock()
    prom.get_request_count.return_value = prom.get_success_count.return_value = 1
    prom.get_error_count.return_value = 0
    prom.get_avg_latency_ms.return_value = 7
    prom.get_top_tools.return_value = prom.get_daily_calls.return_value = []
    service = MetricsService(prom, loki)
    sub = uuid4()
    now = int(datetime.now(UTC).timestamp())
    route = respx_mock.get(f"{loki._base_url}/loki/api/v1/query_range").respond(
        json={
            "status": "success",
            "data": {
                "resultType": "matrix",
                "result": [
                    {"metric": {"code": "302"}, "values": [[now, "1"], [now - 86400 * 10, "2"]]},
                    {"metric": {"code": "500"}, "values": [[now - 86400, "1"]]},
                ],
            },
        }
    )
    summary = await service.get_usage_summary("owner", "tenant", [sub])
    query = route.calls.last.request.url.params["query"]
    assert str(sub) in query and 'tenant="tenant"' in query
    assert "API key request completed" in query and "count_over_time" in query
    assert summary.today.total_calls == summary.today.success_count == 2
    assert summary.this_week.error_count == 1
    assert summary.this_month.success_rate == 80
    assert summary.today.avg_latency_ms == 7
    assert summary.daily_calls[-1].calls == 1
    assert summary.rest_calls_included is True
    route.mock(side_effect=httpx.ConnectTimeout("offline"))
    partial = await service.get_usage_summary("owner", "tenant", [sub])
    assert (partial.today.total_calls, partial.rest_calls_included) == (1, False)


@pytest.mark.integration
async def test_regression_cab_3279_usage_stays_in_tenant(integration_db: AsyncSession) -> None:
    from src.models.mcp_subscription import MCPServer, MCPServerSubscription

    owner = str(uuid4())
    for tenant in ("acme", "default"):
        server = MCPServer(id=uuid4(), name=str(uuid4()), display_name=tenant, description="Test", tenant_id=tenant)
        sub = MCPServerSubscription(
            server_id=server.id,
            subscriber_id=owner,
            subscriber_email="owner@example.org",
            tenant_id=tenant,
            status="active",
        )
        integration_db.add_all([server, sub])
    await integration_db.flush()
    prom = AsyncMock()
    prom.get_request_count.return_value = 0
    service = MetricsService(prometheus=prom)
    subs = await service.get_active_subscriptions(owner, integration_db, tenant_id="acme")
    assert [sub.tool_name for sub in subs] == ["acme"]
    stats = await service.get_dashboard_stats(owner, "acme", integration_db)
    assert stats.active_subscriptions == 1


@pytest.mark.integration
async def test_regression_signup_projection(integration_db):
    from src.models.tenant import Tenant
    from src.services.prospects_service import get_metrics, get_prospect_detail, list_prospects

    tenant = Tenant(
        id=str(uuid4()),
        name="Test",
        description="Example",
        settings={"signup_origin": "self_service", "owner_email": "owner@example.org"},
        provisioning_started_at=datetime.now(UTC),
        provisioning_status="failed",
    )
    integration_db.add(tenant)
    await integration_db.flush()
    detail = await get_prospect_detail(integration_db, tenant.uuid)
    assert detail.status == "pending" and detail.expires_at is None
    assert any(event.metadata.get("status") == "failed" for event in detail.timeline)
    before = await get_metrics(integration_db)
    tenant.provisioning_status = "ready"
    await integration_db.flush()
    page = await list_prospects(integration_db, status="converted", company="Example")
    assert [row.id for row in page.data] == [tenant.uuid]
    assert (await get_metrics(integration_db)).by_status.converted == before.by_status.converted + 1


@pytest.mark.integration
@pytest.mark.parametrize(
    "company",
    ["=CMD|...", "+1+1", "-2+3", "@SUM(1,2)", "\t=1", "\r=1", "  =1", " \ttext", "\ntext", "\uff1d1"],
)
async def test_regression_cab_3279_signup_csv_formulas(integration_db: AsyncSession, company: str) -> None:
    from src.models.tenant import Tenant

    tenant = Tenant(
        id=str(uuid4()),
        name="Signup",
        description=company,
        settings={"signup_origin": "self_service", "owner_email": "+owner@example.org"},
    )
    integration_db.add(tenant)
    await integration_db.flush()

    content = await export_prospects_csv(integration_db)
    rows = csv.DictReader(io.StringIO(content, newline=""))
    row = next(row for row in rows if row["ID"] == str(tenant.uuid))
    assert row["Company"] == "'" + company
    assert row["Email"] == "'+owner@example.org"
    assert row["Source"] == "self_service"
    assert row["NPS Comment"] == ""


@pytest.mark.unit
async def test_regression_cab_3279_invite_csv_text_fields() -> None:
    from src.models.invite import Invite

    invite = Invite(
        id=uuid4(),
        email="owner@example.org",
        company='  Acme, "A+B"',
        status="-2+3",
        source="@SUM(1,2)",
        created_at=datetime.now(UTC),
    )
    db = AsyncMock()
    db.execute.return_value = MagicMock()
    db.execute.return_value.all.return_value = [(invite, 9, "  =1+1", None)]

    content = await export_prospects_csv(db)
    (row,) = csv.DictReader(io.StringIO(content, newline=""))
    assert row["Email"] == invite.email
    assert row["Company"] == invite.company
    assert row["Status"] == "'-2+3"
    assert row["Source"] == "'@SUM(1,2)"
    assert row["NPS Score"] == "9"
    assert row["NPS Comment"] == "'  =1+1"


@pytest.mark.integration
@pytest.mark.parametrize(
    "limit",
    [
        None,
        "rate_limit_per_second",
        "rate_limit_per_minute",
        "daily_request_limit",
        "monthly_request_limit",
        "burst_limit",
    ],
)
async def test_regression_cab_3279_demo_requires_route_and_enforceable_plan(
    integration_db: AsyncSession, monkeypatch: pytest.MonkeyPatch, limit: str | None
) -> None:
    from src.models.plan import Plan
    from src.models.portal_application import PortalApplication
    from src.models.subscription import Subscription
    from src.services.provisioning_service import _provision_with_session

    async with AsyncSession(
        bind=await integration_db.connection(), expire_on_commit=False, join_transaction_mode="create_savepoint"
    ) as db:
        app = PortalApplication(
            id=uuid4(),
            owner_id=str(uuid4()),
            tenant_id="demo-client",
            name="demo",
            display_name="Demo",
            security_profile="api_key",
        )
        sub = Subscription(
            tenant_id=app.tenant_id,
            api_id="demo-api-client",
            api_version="1.0.0",
            application_id=str(app.id),
            application_name=app.name,
            api_name="Demo",
            subscriber_id=app.owner_id,
            subscriber_email="owner@example.org",
            status="active",
        )
        if limit:
            plan = Plan(id=uuid4(), tenant_id=app.tenant_id, name="Limited", slug="limited", **{limit: 5})
            db.add(plan)
            sub.plan_id = str(plan.id)
            monkeypatch.setattr("src.services.provisioning_service.verify_demo_route", AsyncMock(return_value=uuid4()))
        db.add_all([app, sub])
        await _provision_with_session(db, sub, None, "test")
        assert sub.provisioning_status == "failed"
        assert sub.gateway_app_id is None and sub.provisioned_at is None
        if limit:
            assert "limits" in sub.provisioning_error


@pytest.mark.unit
@pytest.mark.parametrize(
    "env,target,explicit",
    [("production", "localhost", True), ("dev", "remote.invalid", True), ("dev", "localhost", False)],
)
def test_regression_reject_unsafe_seed(monkeypatch, env, target, explicit):
    from scripts.demo import seed_client_prospect as demo

    monkeypatch.setattr(demo.settings, "ENVIRONMENT", env)
    monkeypatch.setattr(demo.settings, "DATABASE_URL", f"postgresql://{target}/stoa")
    with pytest.raises(demo.DemoError):
        demo.check_target(explicit)


@pytest.mark.integration
@pytest.mark.parametrize(
    "requires_approval,exempt_role,app_status,expected",
    [
        (None, None, "active", "active"),
        (False, None, "active", "active"),
        (True, "tenant-admin", "active", "pending"),
        (True, "viewer", "active", "active"),
        (False, None, "suspended", "forbidden"),
        (False, None, "active", "limited"),
    ],
)
async def test_regression_cab_3279_demo_plan_approval(
    integration_db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    requires_approval: bool | None,
    exempt_role: str | None,
    app_status: str,
    expected: str,
) -> None:
    from fastapi import HTTPException, Request
    from sqlalchemy import delete
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from src.auth import User
    from src.models.plan import Plan
    from src.models.portal_application import PortalApplication
    from src.models.subscription import Subscription
    from src.repositories.subscription import SubscriptionRepository
    from src.routers.subscriptions import create_subscription
    from src.schemas.subscription import SubscriptionCreate
    from src.services import provisioning_service as service

    factory = async_sessionmaker(integration_db.bind, expire_on_commit=False)
    owner = str(uuid4())
    tenant = service.DEMO_TENANT
    app = PortalApplication(
        owner_id=owner,
        tenant_id=tenant,
        name="demo",
        display_name="Demo",
        security_profile="api_key",
        status=app_status,
    )
    route_id = uuid4()
    user = User(id=owner, tenant_id=tenant, username="demo", email="demo@example.org", roles=["viewer"])
    monkeypatch.setattr("src.database.get_async_session_factory", lambda: factory)
    called = []

    async def verify(session):
        assert session is not db
        ids = await SubscriptionRepository(session).usage_ids(tenant, owner)
        assert len(ids) == 1
        assert (await session.get(Subscription, ids[0])).status == "active"
        called.append(ids[0])
        return route_id

    monkeypatch.setattr(service, "verify_demo_route", verify)
    async with factory() as db:
        db.add(app)
        plan_id = uuid4() if requires_approval is not None else None
        if plan_id:
            db.add(
                Plan(
                    id=plan_id,
                    slug=str(plan_id),
                    name="Demo",
                    tenant_id=tenant,
                    requires_approval=requires_approval,
                    rate_limit_per_minute=60 if expected == "limited" else None,
                    auto_approve_roles=[exempt_role] if exempt_role else None,
                )
            )
        await db.commit()
        try:
            request = SubscriptionCreate(
                application_id=str(app.id),
                application_name=app.name,
                api_id=service.DEMO_API,
                api_name=service.DEMO_API,
                api_version=service.DEMO_VERSION,
                tenant_id=tenant,
                plan_id=str(plan_id) if plan_id else None,
            )
            raw = Request({"type": "http", "headers": []})
            if expected in ("forbidden", "limited"):
                with pytest.raises(HTTPException) as exc:
                    await create_subscription(request, raw, user, db)
                assert exc.value.status_code == (403 if expected == "forbidden" else 400)
                assert await SubscriptionRepository(db).get_by_application_and_api(str(app.id), request.api_id) is None
                assert not called
                return

            monkeypatch.setattr("src.routers.subscriptions._notify_tenant_admins", AsyncMock())
            result = await create_subscription(request, raw, user, db)
            assert result.plan_id == request.plan_id
            assert result.status == expected
            if expected == "pending":
                assert not called and result.gateway_app_id is None
                return
            assert called == [result.id]
            assert result.status == "active" and result.provisioning_status == "ready"
            assert result.gateway_app_id == str(route_id) and result.provisioned_at and not result.provisioning_error
            sub = await db.get(Subscription, result.id)
            sub.status = "revoked"
            await db.flush()
            repo = SubscriptionRepository(db)
            assert await repo.usage_ids(tenant, owner) == [sub.id]
            assert not await repo.usage_ids("other", owner)
            assert not await repo.usage_ids(tenant, str(uuid4()))
        finally:
            await db.rollback()
            await db.execute(delete(Subscription).where(Subscription.subscriber_id == owner))
            await db.execute(delete(PortalApplication).where(PortalApplication.owner_id == owner))
            if plan_id:
                await db.execute(delete(Plan).where(Plan.id == plan_id))
            await db.commit()


@pytest.mark.integration
async def test_regression_seed_and_route(integration_db, monkeypatch, respx_mock):
    from scripts.demo import seed_client_prospect as demo
    from sqlalchemy import select

    from src.adapters.stoa.mappers import map_api_spec_to_stoa
    from src.models.gateway_deployment import GatewayDeployment
    from src.models.tenant import Tenant
    from src.services.prospects_service import get_prospect_detail

    for key, value in {
        "ENVIRONMENT": "dev",
        "KEYCLOAK_REALM": "stoa",
        "KEYCLOAK_URL": "http://localhost:8080",
        "KEYCLOAK_INTERNAL_URL": "",
        "DATABASE_URL": "postgresql://postgres/stoa",
    }.items():
        monkeypatch.setattr(demo.settings, key, value)
    monkeypatch.setenv("DEMO_CLIENT_TEMP_PASSWORD", str(uuid4()))
    kc = AsyncMock()
    kc._admin = MagicMock()
    kc._find_tenant_group = MagicMock(return_value=None)
    kc.get_user_id_by_username.return_value = None
    kc.setup_tenant_group.return_value = "group"
    kc.create_user.return_value = "client"
    kc.get_user_roles.return_value = ["viewer"]
    kc._admin.get_user_groups.return_value = [{"id": "group"}]
    gateway = demo.GatewayInstance(
        name="gateway-demo-edge-mcp-dev",
        display_name="Demo",
        environment="dev",
        gateway_type=demo.GatewayType.STOA_EDGE_MCP,
        base_url="http://gateway-demo:8080",
    )
    integration_db.add(gateway)
    await integration_db.flush()
    async with AsyncSession(
        bind=await integration_db.connection(), expire_on_commit=False, join_transaction_mode="create_savepoint"
    ) as db:
        route = respx_mock.get("http://gateway-demo:8080/admin/apis")

        async def sync(_delay):
            dep = await db.scalar(select(GatewayDeployment).where(GatewayDeployment.gateway_instance_id == gateway.id))
            dep.sync_status = "synced"
            dep.synced_generation = dep.desired_generation
            await db.flush()
            route.respond(json=[map_api_spec_to_stoa(dep.desired_state, demo.DEMO_TENANT)])

        monkeypatch.setattr(demo, "asyncio", MagicMock(sleep=sync))
        first = await demo.seed(db, kc, check=False, local_demo=True)
        tenant = await db.get(Tenant, demo.DEMO_TENANT)
        initial = tenant.settings["demo_prospect"].copy()
        assert initial["id"] != str(tenant.uuid)
        kc._find_tenant_group.return_value = {"id": "group", "attributes": {"stoa_tenant_id": [demo.DEMO_TENANT]}}
        kc.get_user_id_by_username.return_value = "client"
        kc.get_user.return_value = {
            "enabled": True,
            "username": demo.CLIENT,
            "email": demo.CLIENT,
            "attributes": {"tenant_id": [demo.DEMO_TENANT]},
        }
        api = await db.get(demo.APICatalog, demo.UUID(first["route_id"]))
        api.portal_published = False
        await db.flush()
        for check in (False, False, True):
            assert await demo.seed(db, kc, check=check, local_demo=True) == first
            assert tenant.settings["demo_prospect"] == initial
        kc.create_user.assert_awaited_once()
        detail = await get_prospect_detail(db, demo.UUID(initial["id"]))
        assert detail.email == demo.PROSPECT and detail.status == "pending"
        dep = await db.scalar(select(GatewayDeployment).where(GatewayDeployment.gateway_instance_id == gateway.id))
        from src.auth import User
        from src.routers.portal import get_portal_api

        viewer = User(id="client", username="demo", email=demo.CLIENT, tenant_id=tenant.id, roles=["viewer"])
        published = await get_portal_api(demo.DEMO_API, viewer, db)
        assert published.is_promoted and published.deployments["dev"] and "api-key" in published.tags
        assert published.version == demo.DEMO_VERSION
        dep.desired_generation += 1
        await db.flush()
        with pytest.raises(ValueError, match="Stale"):
            await demo.verify_demo_route(db)
        dep.desired_generation -= 1
        await db.flush()
        expected = map_api_spec_to_stoa(dep.desired_state, demo.DEMO_TENANT)
        for live in (
            [],
            [expected, expected],
            [{**expected, "require_auth": False}],
            [{**expected, "spec_hash": "stale"}],
        ):
            route.respond(json=live)
            with pytest.raises(ValueError, match="mismatch"):
                await demo.verify_demo_route(db)
        calls = route.call_count
        gateway = await db.get(demo.GatewayInstance, gateway.id)
        gateway.topology = "remote-agent"
        await db.flush()
        with pytest.raises(ValueError, match="acknowledgement"):
            await demo.verify_demo_route(db)
        dep.attempted_generation = dep.desired_generation
        dep.last_sync_success = datetime.now(UTC)
        await db.flush()
        assert await demo.verify_demo_route(db) == api.id
        assert route.call_count == calls
        tenant.settings = {"owner_email": "other@example.org"}
        await db.flush()
        with pytest.raises(demo.DemoError, match="Conflicting"):
            await demo.seed(db, kc, check=False, local_demo=True)


@pytest.mark.integration
async def test_regression_missing_landing_tables(integration_db, monkeypatch):
    from src.models.tenant import Tenant
    from src.services.prospects_service import get_metrics, get_prospect_detail, list_prospects

    tenant = Tenant(
        id=str(uuid4()),
        name="Only signup",
        settings={"signup_origin": "self_service", "owner_email": "owner@example.org"},
    )
    unrelated = Tenant(id=str(uuid4()), name="Admin", settings={"owner_email": "owner@example.org"})
    integration_db.add_all([tenant, unrelated])
    await integration_db.flush()
    # Model the negative to_regclass probe. Execute the full queries in PostgreSQL.
    monkeypatch.setattr(integration_db, "scalar", AsyncMock(return_value=None))
    result = await list_prospects(integration_db, company=tenant.name)
    assert result.meta.total == 1 and result.data[0].id == tenant.uuid
    assert (await get_prospect_detail(integration_db, tenant.uuid)).expires_at is None
    assert await get_prospect_detail(integration_db, unrelated.uuid) is None
    assert (await get_metrics(integration_db)).by_status.pending >= 1
    monkeypatch.setattr(integration_db, "scalar", AsyncMock(side_effect=RuntimeError("database down")))
    with pytest.raises(RuntimeError, match="database down"):
        await list_prospects(integration_db)


@pytest.mark.integration
async def test_regression_invite_signup_merge_without_landing_writes(integration_db, monkeypatch):
    from datetime import timedelta

    from sqlalchemy import literal, select
    from sqlalchemy.orm import aliased

    from src.models.tenant import Tenant
    from src.services import prospects_service as service

    tenant = Tenant(
        id=str(uuid4()),
        name="Merged",
        settings={"signup_origin": "self_service", "owner_email": "owner@example.org"},
        provisioning_status="ready",
    )
    integration_db.add(tenant)
    await integration_db.flush()
    invitation = uuid4()
    now = datetime.now(UTC)
    # Supply read-only relations, never insert into landing-api tables.
    fixtures = {
        service.Invite: {
            "id": invitation,
            "tenant_id": tenant.id,
            "company": "Merged",
            "source": "invite",
            "email": "OWNER@example.org",
            "status": "opened",
            "created_at": now,
            "opened_at": now,
            "expires_at": now + timedelta(days=1),
        },
        service.ProspectEvent: {
            "id": uuid4(),
            "invite_id": invitation,
            "event_type": "tool_called",
            "timestamp": now,
            "metadata": {},
        },
        service.ProspectFeedback: {
            "id": uuid4(),
            "invite_id": invitation,
            "nps_score": 9,
            "comment": "Useful",
            "created_at": now.replace(tzinfo=None),
        },
    }

    async def relation(_db, model):
        view = select(
            *(literal(fixtures[model].get(c.name), type_=c.type).label(c.name) for c in model.__table__.c)
        ).subquery()
        return aliased(model, view, adapt_on_names=True)

    monkeypatch.setattr(service, "_landing_relation", relation)
    page = await service.list_prospects(integration_db, company="Merged", status="converted")
    assert page.meta.total == 1 and page.data[0].id == tenant.uuid
    detail = await service.get_prospect_detail(integration_db, invitation)
    assert detail.id == tenant.uuid and detail.nps_comment == "Useful"
    assert detail.expires_at == now + timedelta(days=1) and detail.metrics.tools_called_count == 1
    assert (await service.get_metrics(integration_db)).nps.promoters == 1
