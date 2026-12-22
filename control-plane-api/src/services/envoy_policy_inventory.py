"""Attribute the CP policy inventory without broadening an empty binding."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.catalog import APICatalog
from src.models.gateway_deployment import DeploymentSyncStatus, GatewayDeployment
from src.models.gateway_instance import GatewayInstance
from src.models.gateway_policy import GatewayPolicy, GatewayPolicyBinding, PolicyScope
from src.repositories.api_gateway_assignment import gateway_usable_by_tenant
from src.repositories.gateway_policy import GatewayPolicyRepository


def policy_inventory_item(
    policy: GatewayPolicy, gateway: GatewayInstance, *, bindings: list[GatewayPolicyBinding] | None = None
) -> dict:
    bindings = [
        b
        for b in (policy.bindings if bindings is None else bindings)
        if b.enabled and b.gateway_instance_id in (None, gateway.id) and b.tenant_id in (None, gateway.tenant_id)
    ]
    same_tenant = policy.tenant_id in (None, gateway.tenant_id)
    targets = sorted({str(b.api_catalog_id) for b in bindings if b.api_catalog_id}) if same_tenant else []
    applicable = False
    if same_tenant:
        if policy.scope == PolicyScope.API:
            applicable = bool(targets)
        elif policy.scope == PolicyScope.GATEWAY:
            applicable = any(b.gateway_instance_id == gateway.id and not b.api_catalog_id for b in bindings)
        elif policy.scope == PolicyScope.TENANT:
            applicable = bool(gateway.tenant_id) and any(
                b.tenant_id == gateway.tenant_id and not b.api_catalog_id for b in bindings
            )
    return {
        "id": str(policy.id),
        "name": policy.name,
        "policy_type": policy.policy_type.value,
        "config": policy.config,
        "priority": policy.priority,
        "enabled": policy.enabled,
        "scope": policy.scope.value,
        "api_catalog_ids": targets,
        "tenant_id": policy.tenant_id or (gateway.tenant_id if policy.scope == PolicyScope.TENANT else "") or "",
        "applicable": applicable,
    }


@dataclass
class EnvoyInventory:
    items: list[dict]
    effective: list[tuple[GatewayPolicy, GatewayPolicyBinding]]

    def counters(self, health: dict | None) -> dict[str, int | None]:
        health = health or {}
        return {
            "effective_policies_count": len({policy.id for policy, _ in self.effective}),
            "reported_policies_count": health.get("policies_count"),
            "sync_applied": health.get("sync_applied"),
            "sync_removed": health.get("sync_removed"),
            "sync_failed": health.get("sync_failed"),
        }


async def envoy_inventory(
    db: AsyncSession, gateway: GatewayInstance, tenant_filter: str | None = None
) -> EnvoyInventory:
    """Restrict API bindings to live routes on this gateway, using catalog ownership."""
    query = (
        select(APICatalog.id, APICatalog.tenant_id)
        .join(GatewayDeployment, GatewayDeployment.api_catalog_id == APICatalog.id)
        .where(
            GatewayDeployment.gateway_instance_id == gateway.id,
            GatewayDeployment.sync_status != DeploymentSyncStatus.DELETING,
            APICatalog.deleted_at.is_(None),
        )
    )
    if tenant_filter:
        query = query.where(APICatalog.tenant_id == tenant_filter)
    allowed: set[UUID] = {
        api_id for api_id, tenant in (await db.execute(query)).all() if gateway_usable_by_tenant(gateway, tenant)
    }
    policies = await GatewayPolicyRepository(db).list_all(tenant_id=gateway.tenant_id)
    inventory = EnvoyInventory([], [])
    for policy in sorted(policies, key=lambda p: (p.priority, p.name, str(p.id))):
        # list_all(None) also returns tenant-owned policies.
        if policy.tenant_id not in (None, gateway.tenant_id):
            continue
        bindings = [
            b
            for b in policy.bindings
            if b.enabled
            and b.gateway_instance_id in (None, gateway.id)
            and b.tenant_id in (None, gateway.tenant_id)
            and (
                (policy.scope == PolicyScope.API and b.api_catalog_id in allowed)
                or (
                    policy.scope == PolicyScope.GATEWAY and b.gateway_instance_id == gateway.id and not b.api_catalog_id
                )
                or (
                    policy.scope == PolicyScope.TENANT
                    and b.tenant_id
                    and b.tenant_id == gateway.tenant_id
                    and not b.api_catalog_id
                )
            )
        ]
        item = policy_inventory_item(policy, gateway, bindings=bindings)
        if item["enabled"] and item["applicable"]:
            inventory.effective.extend((policy, b) for b in sorted(bindings, key=lambda b: str(b.id)))
        else:
            # Connect reconciles removals by ID. Never send an out-of-scope configuration.
            item["config"] = {}
        inventory.items.append(item)
    return inventory
