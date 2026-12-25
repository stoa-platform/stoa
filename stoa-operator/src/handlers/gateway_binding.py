"""kopf handlers for GatewayBinding CRD (gostoa.dev/v1alpha1)."""

import logging
import time
from collections.abc import Mapping
from datetime import UTC, datetime

import httpx
import kopf

from src.config import settings
from src.cp_client import CATALOG_ENTRIES_LIMIT, cp_client
from src.metrics import (
    DRIFT_DETECTED_TOTAL,
    DRIFT_REMEDIATED_TOTAL,
    RESOURCES_MANAGED,
    record_reconciliation,
)
from src.telemetry_redaction import log_failure

logger = logging.getLogger(__name__)

GROUP = "gostoa.dev"
VERSION = "v1alpha1"
PLURAL = "gatewaybindings"

TENANT_LABEL = "gostoa.dev/tenant"
DEPLOYABLE_STATUSES = ("ready", "published", "active")


async def _resolve_gateway(gw_name: str) -> dict:
    """Resolve a gatewayRef name to a CP API gateway instance."""
    gw = await cp_client.get_gateway_by_name(gw_name)
    if not gw:
        raise kopf.TemporaryError("Gateway not found", delay=30)
    return gw


def _resolve_tenant(labels: Mapping[str, str] | None, gateway: dict) -> str | None:
    """Tenant of a binding: its label, else the owner of the gateway."""
    tenant = (labels or {}).get(TENANT_LABEL)
    owner = gateway.get("tenant_id")
    if tenant and owner and tenant != owner:
        raise kopf.PermanentError("Gateway belongs to another tenant")
    return tenant or owner


async def _resolve_catalog_id(api_ref: dict, tenant_id: str | None) -> str:
    """Resolve an apiRef to the CP API catalog entry of this tenant, name and version.

    A reference that several entries match is refused: the first one could be
    the API of another tenant.
    """
    name, version = api_ref.get("name", "unknown"), api_ref.get("version")

    def matches(entry: dict) -> bool:
        return (not tenant_id or entry.get("tenant_id") == tenant_id) and (
            not version or entry.get("version") == version
        )

    entries = await cp_client.get_catalog_entries()
    found = {e["id"] for e in entries if e.get("api_name") == name and matches(e)}

    # The catalog holds one entry at most for a tenant, a name and a version.
    unique = found and tenant_id and version
    if len(entries) >= CATALOG_ENTRIES_LIMIT and not unique:
        if not tenant_id:
            # The rest of the catalog can hold an API of another tenant with this name.
            raise kopf.PermanentError(
                f"Catalog too large to find apiRef without a tenant: set the label {TENANT_LABEL}"
            )
        apis = [
            api
            for api in await cp_client.list_catalog_apis(tenant_id)
            if matches(api) and api.get("status") in DEPLOYABLE_STATUSES
        ]
        # The list does not give the exact name, which can differ from the id and from
        # the display name: these only tell which APIs to read first.
        apis.sort(key=lambda api: name not in (api["id"], api.get("display_name")))
        for api in apis:
            detail = await cp_client.get_api_lifecycle(api["tenant_id"], api["id"])
            if detail["api_name"] == name:
                found.add(detail["catalog_id"])
                if version:
                    break

    if not found:
        raise kopf.PermanentError("API not found in catalog")
    if len(found) > 1:
        raise kopf.PermanentError(
            f"apiRef matches several APIs: set apiRef.version and the label {TENANT_LABEL}"
        )
    return found.pop()


async def _deploy(spec: dict, labels: Mapping[str, str] | None) -> str:
    """Deploy the API of a binding on its gateway and return the deployment id."""
    gateway = await _resolve_gateway(spec.get("gatewayRef", {}).get("name", "unknown"))
    tenant_id = _resolve_tenant(labels, gateway)
    catalog_id = await _resolve_catalog_id(spec.get("apiRef", {}), tenant_id)
    deployments = await cp_client.create_deployment(catalog_id, [gateway["id"]])
    return deployments[0].get("id", "") if deployments else ""


async def _redeploy(spec: dict, labels: Mapping[str, str] | None, old_id: str) -> str:
    """Move a binding to the deployment of its new references.

    The old deployment goes only after the new one is accepted. A retry is safe:
    the API returns the same deployment for the same API and gateway.
    """
    new_id = await _deploy(spec, labels)
    if not new_id:
        raise kopf.TemporaryError("Deployment not created", delay=30)
    if not old_id:
        RESOURCES_MANAGED.labels(kind="gwb").inc()
    elif old_id != new_id:
        await cp_client.delete_deployment(old_id)
    return new_id


def _target(body: dict) -> tuple:
    """What a deployment depends on in a binding."""
    spec = body.get("spec") or {}
    labels = (body.get("metadata") or {}).get("labels") or {}
    return spec.get("apiRef"), spec.get("gatewayRef"), labels.get(TENANT_LABEL)


@kopf.on.create(GROUP, VERSION, PLURAL)
async def on_gwb_create(
    spec: dict,
    name: str,
    namespace: str,
    patch: kopf.Patch,
    status: dict | None = None,
    labels: Mapping[str, str] | None = None,
    **_kwargs: object,
) -> dict:
    """Create deployment in CP API when a GatewayBinding is created."""
    start = time.monotonic()
    logger.info("GWB create started")

    try:
        await cp_client.connect()
        patch.status["gatewayResourceId"] = await _deploy(spec, labels)
        patch.status["syncStatus"] = "synced"
        patch.status["syncAttempts"] = 1
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        patch.status["syncError"] = ""
        RESOURCES_MANAGED.labels(kind="gwb").inc()
        record_reconciliation("gwb", "create", "success", time.monotonic() - start)
        return {"message": "GatewayBinding deployed"}

    except (kopf.TemporaryError, kopf.PermanentError) as exc:
        patch.status["syncStatus"] = "error"
        patch.status["syncError"] = str(exc)
        record_reconciliation("gwb", "create", "error", time.monotonic() - start)
        raise
    except httpx.HTTPStatusError as exc:
        msg = log_failure(logger.error, "GWB create", exc)
        patch.status["syncStatus"] = "error"
        patch.status["syncError"] = msg
        patch.status["syncAttempts"] = ((status or {}).get("syncAttempts") or 0) + 1
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        record_reconciliation("gwb", "create", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=30) from None
    except httpx.RequestError as exc:
        msg = log_failure(logger.error, "GWB create", exc)
        patch.status["syncStatus"] = "error"
        patch.status["syncError"] = msg
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        record_reconciliation("gwb", "create", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=60) from None
    finally:
        await cp_client.close()


@kopf.on.update(GROUP, VERSION, PLURAL)
async def on_gwb_update(
    spec: dict,
    old: dict,
    new: dict,
    name: str,
    namespace: str,
    status: dict,
    diff: object,
    patch: kopf.Patch,
    labels: Mapping[str, str] | None = None,
    **_kwargs: object,
) -> dict:
    """Move the deployment when a reference changes, and force its sync."""
    start = time.monotonic()
    moved = _target(old) != _target(new)
    if old.get("spec", {}) == new.get("spec", {}) and not moved:
        logger.debug("GWB update skipped")
        return {"message": "GatewayBinding update skipped"}

    deployment_id = status.get("gatewayResourceId", "")
    if not deployment_id and not moved:
        logger.warning("GWB update pending")
        raise kopf.TemporaryError("Missing gatewayResourceId", delay=15)

    logger.info("GWB update started")

    try:
        await cp_client.connect()
        if moved:
            deployment_id = await _redeploy(spec, labels, deployment_id)
            patch.status["gatewayResourceId"] = deployment_id
        # After a move too: a gateway that names its routes after the API can
        # drop the new route together with the old deployment.
        await cp_client.force_sync_deployment(deployment_id)

        patch.status["syncStatus"] = "synced"
        patch.status["syncAttempts"] = (status.get("syncAttempts") or 0) + 1
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        patch.status["syncError"] = ""
        record_reconciliation("gwb", "update", "success", time.monotonic() - start)
        return {"message": "GatewayBinding re-synced"}

    except (kopf.TemporaryError, kopf.PermanentError) as exc:
        patch.status["syncStatus"] = "error"
        patch.status["syncError"] = str(exc)
        record_reconciliation("gwb", "update", "error", time.monotonic() - start)
        raise
    except httpx.HTTPStatusError as exc:
        msg = log_failure(logger.error, "GWB update", exc)
        patch.status["syncStatus"] = "error"
        patch.status["syncError"] = msg
        patch.status["syncAttempts"] = (status.get("syncAttempts") or 0) + 1
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        record_reconciliation("gwb", "update", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=30) from None
    except httpx.RequestError as exc:
        msg = log_failure(logger.error, "GWB update", exc)
        patch.status["syncStatus"] = "error"
        patch.status["syncError"] = msg
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        record_reconciliation("gwb", "update", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=60) from None
    finally:
        await cp_client.close()


@kopf.on.delete(GROUP, VERSION, PLURAL)
async def on_gwb_delete(
    spec: dict,
    name: str,
    namespace: str,
    status: dict,
    **_kwargs: object,
) -> None:
    """Delete deployment from CP API when CRD is deleted."""
    start = time.monotonic()
    deployment_id = status.get("gatewayResourceId", "")
    logger.info("GWB delete started")

    if not deployment_id:
        logger.info("GWB delete skipped")
        return

    try:
        await cp_client.connect()
        await cp_client.delete_deployment(deployment_id)
        logger.info("GWB delete succeeded")
        RESOURCES_MANAGED.labels(kind="gwb").dec()
        record_reconciliation("gwb", "delete", "success", time.monotonic() - start)
    except httpx.HTTPStatusError as exc:
        msg = log_failure(logger.error, "GWB delete", exc)
        record_reconciliation("gwb", "delete", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=30) from None
    except httpx.RequestError as exc:
        msg = log_failure(logger.error, "GWB delete", exc)
        record_reconciliation("gwb", "delete", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=60) from None
    finally:
        await cp_client.close()


@kopf.on.resume(GROUP, VERSION, PLURAL)
async def on_gwb_resume(
    spec: dict,
    status: dict,
    name: str,
    namespace: str,
    patch: kopf.Patch,
    labels: Mapping[str, str] | None = None,
    **_kwargs: object,
) -> None:
    """Reconcile existing GatewayBindings on operator startup."""
    start = time.monotonic()
    deployment_id = status.get("gatewayResourceId", "")
    sync_status = status.get("syncStatus", "unknown")
    logger.info("GWB resume started")

    try:
        await cp_client.connect()

        if deployment_id:
            # Verify deployment still exists
            try:
                dep = await cp_client.get_deployment(deployment_id)
                patch.status["syncStatus"] = dep.get("sync_status", sync_status)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    logger.warning("GWB resume status=404")
                    patch.status["gatewayResourceId"] = await _deploy(spec, labels)
                    patch.status["syncStatus"] = "synced"
                else:
                    raise
        else:
            # No deployment yet — create one
            patch.status["gatewayResourceId"] = await _deploy(spec, labels)
            patch.status["syncStatus"] = "synced"

        patch.status["syncError"] = ""
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        RESOURCES_MANAGED.labels(kind="gwb").inc()
        record_reconciliation("gwb", "resume", "success", time.monotonic() - start)

    except (kopf.TemporaryError, kopf.PermanentError) as exc:
        patch.status["syncStatus"] = "error"
        patch.status["syncError"] = str(exc)
        record_reconciliation("gwb", "resume", "error", time.monotonic() - start)
        raise
    except httpx.HTTPStatusError as exc:
        msg = log_failure(logger.error, "GWB resume", exc)
        patch.status["syncError"] = msg
        record_reconciliation("gwb", "resume", "error", time.monotonic() - start)
    except httpx.RequestError as exc:
        msg = log_failure(logger.error, "GWB resume", exc)
        patch.status["syncError"] = msg
        record_reconciliation("gwb", "resume", "error", time.monotonic() - start)
    finally:
        await cp_client.close()


@kopf.on.timer(GROUP, VERSION, PLURAL, interval=settings.RECONCILE_INTERVAL_SECONDS)
async def on_gwb_timer(
    spec: dict,
    status: dict,
    name: str,
    namespace: str,
    patch: kopf.Patch,
    **_kwargs: object,
) -> None:
    """Periodic sync check and auto-remediation for GatewayBinding resources."""
    start = time.monotonic()
    deployment_id = status.get("gatewayResourceId", "")
    if not deployment_id:
        logger.debug("GWB timer skipped")
        return

    previous_sync = status.get("syncStatus", "unknown")

    try:
        await cp_client.connect()
        dep = await cp_client.get_deployment(deployment_id)
        cp_sync_status = dep.get("sync_status", "unknown")

        if cp_sync_status in ("drifted", "error") and previous_sync == "synced":
            logger.warning("GWB drift detected")
            DRIFT_DETECTED_TOTAL.labels(kind="gwb", drift_type="sync_drifted").inc()

            # Auto-remediate
            try:
                await cp_client.force_sync_deployment(deployment_id)
                logger.info("GWB remediation succeeded")
                DRIFT_REMEDIATED_TOTAL.labels(kind="gwb").inc()
                patch.status["syncStatus"] = "synced"
                patch.status["syncError"] = ""
            except (httpx.HTTPStatusError, httpx.RequestError) as sync_exc:
                msg = log_failure(logger.warning, "GWB Auto-remediation", sync_exc)
                patch.status["syncStatus"] = "error"
                patch.status["syncError"] = msg

        elif cp_sync_status == "synced":
            if previous_sync == "error":
                logger.info("GWB recovery succeeded")
            patch.status["syncStatus"] = "synced"
            patch.status["syncError"] = ""
        else:
            patch.status["syncStatus"] = cp_sync_status

        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        record_reconciliation("gwb", "timer", "success", time.monotonic() - start)

    except (httpx.HTTPStatusError, httpx.RequestError) as exc:
        msg = log_failure(logger.warning, "GWB Timer sync check", exc)
        patch.status["syncError"] = msg
        record_reconciliation("gwb", "timer", "error", time.monotonic() - start)
    finally:
        await cp_client.close()
