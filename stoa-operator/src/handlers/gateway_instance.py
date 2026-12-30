"""kopf handlers for GatewayInstance CRD (gostoa.dev/v1alpha1)."""

import logging
import time
from collections.abc import Mapping
from datetime import UTC, datetime

import httpx
import kopf

from src.config import settings
from src.cp_client import cp_client
from src.metrics import DRIFT_DETECTED_TOTAL, RESOURCES_MANAGED, record_reconciliation
from src.telemetry_redaction import log_failure

logger = logging.getLogger(__name__)

GROUP = "gostoa.dev"
VERSION = "v1alpha1"
PLURAL = "gatewayinstances"


def _spec_to_registration(spec: Mapping, name: str | None) -> dict:
    """Map CRD spec to CP API gateway registration payload."""
    registration = {
        "name": name,
        "display_name": spec.get("displayName", name),
        "gateway_type": spec.get("gatewayType", "stoa"),
        "base_url": spec.get("baseUrl", ""),
        "environment": spec.get("environment", "dev"),
        "mode": spec.get("mode", "edge-mcp"),
    }
    if spec.get("tenantId"):
        registration["tenant_id"] = spec["tenantId"]
    return registration


@kopf.on.create(GROUP, VERSION, PLURAL)
async def on_gwi_create(
    spec: Mapping,
    name: str | None,
    namespace: str | None,
    patch: kopf.Patch,
    **_kwargs: object,
) -> dict:
    """Register gateway in CP API when a GatewayInstance is created."""
    start = time.monotonic()
    logger.info("GWI create started")

    try:
        await cp_client.connect()
        result = await cp_client.register_gateway(_spec_to_registration(spec, name))
        gw_id = result.get("id", "")
        patch.status["cpGatewayId"] = gw_id
        patch.status["error"] = ""
        patch.status["lastHealthCheck"] = datetime.now(UTC).isoformat()

        # Registration succeeded. Retrying create would duplicate the gateway name.
        try:
            health = await cp_client.health_check_gateway(gw_id)
            patch.status["phase"] = health.get("status", "offline")
        except (httpx.HTTPStatusError, httpx.RequestError) as exc:
            log_failure(logger.warning, "GWI post-registration health check", exc)
            patch.status["phase"] = "offline"

        RESOURCES_MANAGED.labels(kind="gwi").inc()
        record_reconciliation("gwi", "create", "success", time.monotonic() - start)
        return {"message": "GatewayInstance registered"}

    except httpx.HTTPStatusError as exc:
        msg = log_failure(logger.error, "GWI create", exc)
        patch.status["phase"] = "error"
        patch.status["error"] = msg
        record_reconciliation("gwi", "create", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=30) from None
    except httpx.RequestError as exc:
        msg = log_failure(logger.error, "GWI create", exc)
        patch.status["phase"] = "error"
        patch.status["error"] = msg
        record_reconciliation("gwi", "create", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=60) from None
    finally:
        await cp_client.close()


@kopf.on.update(GROUP, VERSION, PLURAL)
async def on_gwi_update(
    spec: Mapping,
    old: Mapping | None,
    new: Mapping | None,
    name: str | None,
    namespace: str | None,
    status: Mapping,
    diff: object,
    patch: kopf.Patch,
    **_kwargs: object,
) -> dict:
    """Update gateway in CP API when spec changes."""
    start = time.monotonic()
    old_spec = (old or {}).get("spec", {})
    new_spec = (new or {}).get("spec", {})
    if old_spec == new_spec:
        logger.debug("GWI update skipped")
        return {"message": "GatewayInstance update skipped"}

    gw_id = status.get("cpGatewayId", "")
    if not gw_id:
        logger.warning("GWI update pending")
        raise kopf.TemporaryError("Missing cpGatewayId", delay=15)

    logger.info("GWI update started")

    try:
        await cp_client.connect()
        await cp_client.update_gateway(gw_id, _spec_to_registration(spec, name))

        # Re-trigger health check
        try:
            health = await cp_client.health_check_gateway(gw_id)
            patch.status["phase"] = health.get("status", "offline")
        except (httpx.HTTPStatusError, httpx.RequestError) as exc:
            log_failure(logger.warning, "GWI post-update health check", exc)
            patch.status["phase"] = "offline"

        patch.status["error"] = ""
        patch.status["lastHealthCheck"] = datetime.now(UTC).isoformat()
        record_reconciliation("gwi", "update", "success", time.monotonic() - start)
        return {"message": "GatewayInstance updated"}

    except httpx.HTTPStatusError as exc:
        msg = log_failure(logger.error, "GWI update", exc)
        patch.status["error"] = msg
        record_reconciliation("gwi", "update", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=30) from None
    except httpx.RequestError as exc:
        msg = log_failure(logger.error, "GWI update", exc)
        patch.status["error"] = msg
        record_reconciliation("gwi", "update", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=60) from None
    finally:
        await cp_client.close()


@kopf.on.delete(GROUP, VERSION, PLURAL)
async def on_gwi_delete(
    spec: Mapping,
    name: str | None,
    namespace: str | None,
    status: Mapping,
    **_kwargs: object,
) -> None:
    """Delete gateway from CP API when CRD is deleted."""
    start = time.monotonic()
    gw_id = status.get("cpGatewayId", "")
    logger.info("GWI delete started")

    if not gw_id:
        logger.info("GWI delete skipped")
        return

    try:
        await cp_client.connect()
        await cp_client.delete_gateway(gw_id)
        logger.info("GWI delete succeeded")
        RESOURCES_MANAGED.labels(kind="gwi").dec()
        record_reconciliation("gwi", "delete", "success", time.monotonic() - start)
    except httpx.HTTPStatusError as exc:
        msg = log_failure(logger.error, "GWI delete", exc)
        record_reconciliation("gwi", "delete", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=30) from None
    except httpx.RequestError as exc:
        msg = log_failure(logger.error, "GWI delete", exc)
        record_reconciliation("gwi", "delete", "error", time.monotonic() - start)
        raise kopf.TemporaryError(msg, delay=60) from None
    finally:
        await cp_client.close()


@kopf.on.resume(GROUP, VERSION, PLURAL)
async def on_gwi_resume(
    spec: Mapping,
    status: Mapping,
    name: str | None,
    namespace: str | None,
    patch: kopf.Patch,
    **_kwargs: object,
) -> None:
    """Reconcile existing GatewayInstances on operator startup."""
    start = time.monotonic()
    gw_id = status.get("cpGatewayId", "")
    logger.info("GWI resume started")

    try:
        await cp_client.connect()

        if gw_id:
            # Verify gateway still exists in CP API
            try:
                await cp_client.get_gateway(gw_id)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    logger.warning("GWI resume status=404")
                    result = await cp_client.register_gateway(_spec_to_registration(spec, name))
                    gw_id = result.get("id", "")
                    patch.status["cpGatewayId"] = gw_id
                else:
                    raise

            # Health check
            try:
                health = await cp_client.health_check_gateway(gw_id)
                patch.status["phase"] = health.get("status", "offline")
            except (httpx.HTTPStatusError, httpx.RequestError) as exc:
                log_failure(logger.warning, "GWI resume health check", exc)
                patch.status["phase"] = "offline"
        else:
            # No cpGatewayId — register for the first time
            result = await cp_client.register_gateway(_spec_to_registration(spec, name))
            gw_id = result.get("id", "")
            patch.status["cpGatewayId"] = gw_id
            patch.status["phase"] = "offline"

        patch.status["error"] = ""
        patch.status["lastHealthCheck"] = datetime.now(UTC).isoformat()
        RESOURCES_MANAGED.labels(kind="gwi").inc()
        record_reconciliation("gwi", "resume", "success", time.monotonic() - start)

    except httpx.HTTPStatusError as exc:
        msg = log_failure(logger.error, "GWI resume", exc)
        patch.status["error"] = msg
        record_reconciliation("gwi", "resume", "error", time.monotonic() - start)
    except httpx.RequestError as exc:
        msg = log_failure(logger.error, "GWI resume", exc)
        patch.status["error"] = msg
        record_reconciliation("gwi", "resume", "error", time.monotonic() - start)
    finally:
        await cp_client.close()


@kopf.on.timer(GROUP, VERSION, PLURAL, interval=settings.RECONCILE_INTERVAL_SECONDS)
async def on_gwi_timer(
    spec: Mapping,
    status: Mapping,
    name: str | None,
    namespace: str | None,
    patch: kopf.Patch,
    **_kwargs: object,
) -> None:
    """Periodic health check for GatewayInstance resources."""
    start = time.monotonic()
    gw_id = status.get("cpGatewayId", "")
    if not gw_id:
        logger.debug("GWI timer skipped")
        return

    previous_phase = status.get("phase", "unknown")

    try:
        await cp_client.connect()
        health = await cp_client.health_check_gateway(gw_id)
        current_phase = health.get("status", "offline")

        if previous_phase == "online" and current_phase != "online":
            logger.warning("GWI drift detected")
            DRIFT_DETECTED_TOTAL.labels(kind="gwi", drift_type="health_degraded").inc()
        elif previous_phase != "online" and current_phase == "online":
            logger.info("GWI recovery succeeded")

        patch.status["phase"] = current_phase
        patch.status["lastHealthCheck"] = datetime.now(UTC).isoformat()
        patch.status["error"] = ""
        record_reconciliation("gwi", "timer", "success", time.monotonic() - start)

    except (httpx.HTTPStatusError, httpx.RequestError) as exc:
        msg = log_failure(logger.warning, "GWI Timer health check", exc)
        patch.status["error"] = msg
        record_reconciliation("gwi", "timer", "error", time.monotonic() - start)
    finally:
        await cp_client.close()
