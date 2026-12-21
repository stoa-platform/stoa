"""Prepare the local client demo: python -m scripts.demo.seed_client_prospect --local-demo [--check].

Supply DEMO_CLIENT_TEMP_PASSWORD through the process environment on first creation.
"""

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID, uuid4, uuid5

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.database import get_async_session_factory
from src.models.catalog import APICatalog
from src.models.gateway_instance import GatewayInstance, GatewayType
from src.models.tenant import Tenant
from src.repositories.gateway_deployment import GatewayDeploymentRepository
from src.repositories.tenant import TenantRepository
from src.routers.api_lifecycle import _build_service
from src.services.api_lifecycle.ports import (
    CreateApiDraftCommand,
    DeployApiCommand,
    LifecycleActor,
    PublishApiCommand,
    ValidateApiDraftCommand,
)
from src.services.keycloak_service import KeycloakService
from src.services.provisioning_service import DEMO_API, DEMO_BACKEND, DEMO_TENANT, DEMO_VERSION, verify_demo_route

CLIENT = "client-demo@gostoa.local"
PROSPECT = "prospect-demo@gostoa.local"
ACTOR = LifecycleActor("demo-seed", None, "demo-seed", "service")
LOCAL = {"localhost", "127.0.0.1", "::1"}
SPEC = {
    "openapi": "3.0.3",
    "info": {"title": DEMO_API, "version": DEMO_VERSION},
    "servers": [{"url": DEMO_BACKEND}],
    "paths": {
        "/get": {
            "get": {
                "operationId": "getDemo",
                "summary": "Echo the request",
                "responses": {"200": {"description": "Echo from the demo backend"}},
            }
        }
    },
    "components": {"securitySchemes": {"ApiKey": {"type": "apiKey", "in": "header", "name": "X-API-Key"}}},
    "security": [{"ApiKey": []}],
}


class DemoError(RuntimeError):
    """Safe, actionable diagnostic for the operator."""


def require(condition: object, message: str) -> None:
    if not condition:
        raise DemoError(message)


def check_target(local_demo: bool) -> None:
    db = make_url(settings.DATABASE_URL)
    require(local_demo and settings.ENVIRONMENT == "dev", "Expected --local-demo and development environment")
    require(
        db.host in LOCAL | {"postgres"} and db.database in {"stoa_platform", "stoa", "stoa_demo"} and not db.query,
        "Expected local demo database",
    )
    for address in (settings.KEYCLOAK_URL, settings.keycloak_internal_url):
        url = urlsplit(address)
        require(
            url.scheme in ("http", "https")
            and url.hostname in LOCAL | {"keycloak"}
            and not url.username
            and not url.query,
            "Expected local Keycloak",
        )
    require(settings.KEYCLOAK_REALM == "stoa", "Expected stoa realm")


def prospect(tenant_id: UUID, existing: dict | None) -> dict:
    data = {
        "id": str(uuid5(tenant_id, PROSPECT)),
        "email": PROSPECT,
        "company": "Prospect Demo",
        "source": "demo_seed",
        "created_at": datetime.now(UTC).isoformat(),
    }
    if existing is not None:
        data["created_at"] = existing["created_at"]
        require(data == existing and datetime.fromisoformat(data["created_at"]).tzinfo, "Conflicting demo prospect")
    return data


async def seed(db: AsyncSession, kc: KeycloakService, *, check: bool, local_demo: bool) -> dict:
    check_target(local_demo)
    gateway = (
        await db.scalars(
            select(GatewayInstance).where(
                GatewayInstance.name.in_(["gateway-demo-edge-mcp-dev", "gateway-demo", "gateway-demo-edgemcp-dev"]),
                GatewayInstance.enabled.is_(True),
                GatewayInstance.deleted_at.is_(None),
            )
        )
    ).one_or_none()
    require(
        gateway
        and urlsplit(gateway.base_url).scheme in ("http", "https")
        and gateway.environment == "dev"
        and gateway.tenant_id in (None, DEMO_TENANT)
        and gateway.gateway_type in (GatewayType.STOA_EDGE_MCP, GatewayType.STOA)
        and urlsplit(gateway.base_url).hostname in LOCAL | {"gateway-demo", "stoa-gateway"},
        "Expected one registered local demo gateway in dev",
    )
    repo = TenantRepository(db)
    tenant = await repo.get_by_id(DEMO_TENANT)
    if tenant:
        require(tenant.status == "active" and tenant.settings.get("demo_client") == CLIENT, "Conflicting demo tenant")
    api = (
        await db.scalars(select(APICatalog).where((APICatalog.api_id == DEMO_API) | (APICatalog.api_name == DEMO_API)))
    ).one_or_none()
    existing_publications = {}
    if api:
        require(
            tenant
            and api.tenant_id == DEMO_TENANT
            and api.api_id == DEMO_API
            and api.version == DEMO_VERSION
            and api.deleted_at is None
            and api.openapi_spec == SPEC
            and api.api_metadata.get("backend_url") == DEMO_BACKEND
            and "api-key" in api.tags
            and api.status in ("draft", "ready"),
            "Conflicting demo API",
        )
        existing_publications = api.api_metadata.get("lifecycle", {}).get("portal_publications", {})
        require(
            all(item["gateway_instance_id"] == str(gateway.id) for item in existing_publications.values()),
            "Conflicting publication target",
        )
    uid = await kc.get_user_id_by_username(CLIENT)
    group = kc._find_tenant_group(DEMO_TENANT)
    require(
        not group or (tenant and group.get("attributes", {}).get("stoa_tenant_id") == [DEMO_TENANT]),
        "Conflicting Keycloak group",
    )
    if group and tenant.kc_group_id:
        require(group["id"] == tenant.kc_group_id, "Conflicting group identity")
    if uid:
        user = await kc.get_user(uid)
        require(
            tenant
            and user
            and user.get("username") == CLIENT
            and user.get("email") == CLIENT
            and user.get("enabled")
            and user.get("attributes", {}).get("tenant_id") == [DEMO_TENANT]
            and set(await kc.get_user_roles(uid)) <= {"viewer", "stoa.consumer"},
            "Conflicting client identity",
        )
    else:
        require(
            not check and os.getenv("DEMO_CLIENT_TEMP_PASSWORD"), "Client missing or temporary password unavailable"
        )
    require(
        not check
        or (tenant and group and uid and api and tenant.settings.get("demo_prospect") and existing_publications),
        "Incomplete demo resources",
    )
    if not tenant:
        tenant = Tenant(id=DEMO_TENANT, uuid=uuid4(), name="Demo Client", settings={"demo_client": CLIENT})
    data = prospect(tenant.uuid, tenant.settings.get("demo_prospect"))
    if not check:
        if not tenant.settings.get("demo_prospect"):
            tenant.settings = {**tenant.settings, "demo_prospect": data}
            await repo.create(tenant)
        await db.commit()
        group_id = await kc.setup_tenant_group(DEMO_TENANT, tenant.name)
        if not uid:
            uid = await kc.create_user(
                CLIENT,
                CLIENT,
                "Demo",
                "Client",
                DEMO_TENANT,
                ["viewer"],
                temporary_password=os.environ["DEMO_CLIENT_TEMP_PASSWORD"],
            )
        if not await kc.get_user_roles(uid):
            await kc.assign_role(uid, "viewer")
        if not any(item["id"] == group_id for item in kc._admin.get_user_groups(uid)):
            await kc.add_user_to_tenant(uid, DEMO_TENANT, group_id)
        tenant.kc_group_id = group_id
        await db.commit()
    require(
        tenant.kc_group_id
        and any(item["id"] == tenant.kc_group_id for item in kc._admin.get_user_groups(uid))
        and set(await kc.get_user_roles(uid)) in ({"viewer"}, {"stoa.consumer"}, {"viewer", "stoa.consumer"}),
        "Missing demo client membership or role",
    )
    lifecycle = _build_service(db)
    if not check:
        if not api:
            await lifecycle.create_draft(
                CreateApiDraftCommand(
                    DEMO_TENANT,
                    DEMO_API,
                    "Demo Client API",
                    DEMO_VERSION,
                    "Echo a GET request through the development gateway.",
                    DEMO_BACKEND,
                    SPEC,
                    tags=("api-key",),
                ),
                ACTOR,
            )
        if not api or api.status == "draft":
            await lifecycle.validate_draft(ValidateApiDraftCommand(DEMO_TENANT, DEMO_API), ACTOR)
        deployments = GatewayDeploymentRepository(db)
        old = await deployments.get_by_api_and_gateway(api.id, gateway.id) if api else None
        retry = bool(
            old
            and (
                old.sync_status in ("error", "drifted")
                or (old.sync_status == "synced" and old.synced_generation != old.desired_generation)
            )
        )
        result = await lifecycle.deploy_to_environment(
            DeployApiCommand(DEMO_TENANT, DEMO_API, "dev", gateway.id, retry), ACTOR
        )
        await db.commit()
        for _ in range(60):
            dep = await deployments.get_by_id(result.deployment_id)
            await db.refresh(dep)
            if dep.sync_status == "synced" and dep.desired_generation == dep.synced_generation:
                break
            require(dep.sync_status != "error", "Development gateway synchronization failed")
            await asyncio.sleep(1)
        else:
            raise DemoError("Timed out waiting for the current deployment generation")
        await lifecycle.publish_to_portal(PublishApiCommand(DEMO_TENANT, DEMO_API, "dev", gateway.id), ACTOR)
        await db.flush()
    state = await lifecycle.get_lifecycle_state(DEMO_TENANT, DEMO_API)
    require(state.portal_published, "Portal publication missing")
    route_id = await verify_demo_route(db)
    if not check:
        await db.commit()
    return {
        "tenant": DEMO_TENANT,
        "client_id": uid,
        "prospect_id": data["id"],
        "api": DEMO_API,
        "route_id": str(route_id),
        "gateway_id": str(gateway.id),
        "deployment": "synced",
        "portal": "published",
    }


async def run(check: bool, local_demo: bool) -> None:
    check_target(local_demo)
    factory = get_async_session_factory()
    require(factory, "Database unavailable")
    kc = KeycloakService()
    await kc.connect()
    try:
        async with factory() as db:
            print(json.dumps(await seed(db, kc, check=check, local_demo=local_demo)))
    finally:
        await kc.disconnect()


def cli() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--local-demo", action="store_true")
    args = parser.parse_args()
    try:
        asyncio.run(run(args.check, args.local_demo))
    except DemoError as exc:
        parser.error(str(exc))
    except Exception as exc:
        parser.error(f"Cannot verify local demo resources ({type(exc).__name__})")


if __name__ == "__main__":
    cli()
