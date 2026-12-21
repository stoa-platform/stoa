"""kopf handlers for GatewayBinding CRD (gostoa.dev/v1alpha1)."""

import logging
import time
from datetime import UTC, datetime

import httpx
import kopf

from src.config import settings
from src.cp_client import cp_client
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


async def _resolve_gateway_id(gw_name: str) -> str:
    """Resolve a gatewayRef name to a CP API gateway_instance_id."""
    gw = await cp_client.get_gateway_by_name(gw_name)
    if not gw:
        raise kopf.TemporaryError("Gateway not found", delay=30)
    return gw["id"]


async def _resolve_catalog_id(api_name: str) -> str:
    """Resolve an apiRef name to a CP API catalog entry id."""
    entries = await cp_client.get_catalog_entries()
    for entry in entries:
        if entry.get("api_name") == api_name:
            return entry["id"]
    raise kopf.PermanentError("API not found in catalog")


@kopf.on.create(GROUP, VERSION, PLURAL)
async def on_gwb_create(
    spec: dict,
    name: str,
    namespace: str,
    patch: kopf.Patch,
    status: dict | None = None,
    **_kwargs: object,
) -> dict:
    """Create deployment in CP API when a GatewayBinding is created."""
    start = time.monotonic()
    api_name = spec.get("apiRef", {}).get("name", "unknown")
    gw_name = spec.get("gatewayRef", {}).get("name", "unknown")
    logger.info("GWB create started")

    try:
        await cp_client.connect()

        gateway_id = await _resolve_gateway_id(gw_name)
        catalog_id = await _resolve_catalog_id(api_name)

        deployments = await cp_client.create_deployment(catalog_id, [gateway_id])
        deployment_id = deployments[0].get("id", "") if deployments else ""

        patch.status["gatewayResourceId"] = deployment_id
        patch.status["syncStatus"] = "synced"
        patch.status["syncAttempts"] = 1
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        patch.status["syncError"] = ""
        RESOURCES_MANAGED.labels(kind="gwb").inc()
        record_reconciliation("gwb", "create", "success", time.monotonic() - start)
        return {"message": "GatewayBinding deployed"}

    except (kopf.TemporaryError, kopf.PermanentError):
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
    **_kwargs: object,
) -> dict:
    """Force re-sync deployment when GatewayBinding spec changes."""
    start = time.monotonic()
    old_spec = old.get("spec", {})
    new_spec = new.get("spec", {})
    if old_spec == new_spec:
        logger.debug("GWB update skipped")
        return {"message": "GatewayBinding update skipped"}

    deployment_id = status.get("gatewayResourceId", "")
    if not deployment_id:
        logger.warning("GWB update pending")
        raise kopf.TemporaryError("Missing gatewayResourceId", delay=15)

    logger.info("GWB update started")

    try:
        await cp_client.connect()
        await cp_client.force_sync_deployment(deployment_id)

        patch.status["syncStatus"] = "synced"
        patch.status["syncAttempts"] = (status.get("syncAttempts") or 0) + 1
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        patch.status["syncError"] = ""
        record_reconciliation("gwb", "update", "success", time.monotonic() - start)
        return {"message": "GatewayBinding re-synced"}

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
    **_kwargs: object,
) -> None:
    """Reconcile existing GatewayBindings on operator startup."""
    start = time.monotonic()
    deployment_id = status.get("gatewayResourceId", "")
    sync_status = status.get("syncStatus", "unknown")
    api_name = spec.get("apiRef", {}).get("name", "unknown")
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
                    gw_name = spec.get("gatewayRef", {}).get("name", "unknown")
                    gateway_id = await _resolve_gateway_id(gw_name)
                    catalog_id = await _resolve_catalog_id(api_name)
                    deployments = await cp_client.create_deployment(catalog_id, [gateway_id])
                    new_id = deployments[0].get("id", "") if deployments else ""
                    patch.status["gatewayResourceId"] = new_id
                    patch.status["syncStatus"] = "synced"
                else:
                    raise
        else:
            # No deployment yet — create one
            gw_name = spec.get("gatewayRef", {}).get("name", "unknown")
            gateway_id = await _resolve_gateway_id(gw_name)
            catalog_id = await _resolve_catalog_id(api_name)
            deployments = await cp_client.create_deployment(catalog_id, [gateway_id])
            new_id = deployments[0].get("id", "") if deployments else ""
            patch.status["gatewayResourceId"] = new_id
            patch.status["syncStatus"] = "synced"

        patch.status["syncError"] = ""
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        RESOURCES_MANAGED.labels(kind="gwb").inc()
        record_reconciliation("gwb", "resume", "success", time.monotonic() - start)

    except (kopf.TemporaryError, kopf.PermanentError):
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
