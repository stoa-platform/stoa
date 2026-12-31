"""kopf handlers for GatewayBinding CRD (gostoa.dev/v1alpha1)."""

import asyncio
import logging
import time
from collections.abc import Mapping
from datetime import UTC, datetime

import aiohttp
import httpx
import kopf
from kopf._cogs.clients import api, errors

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

# Status endpoints of indexed bindings, including peers that share a gateway route.
_status_urls: dict[str, str] = {}
# Deployments in use, by uid of the binding. The API keeps one per API and gateway,
# so bindings can share one, and a binding holds two until its move ends.
_held: dict[str, set[str]] = {}
# Deployments that a move deleted, by uid, until the gateway has dropped them.
_leaving: dict[str, set[str]] = {}
# What the gateway names after a deployment, by id of the deployment.
_routes: dict[str, tuple] = {}
# The same, for the deployments that were deleted and may still be on their gateway.
_removed: dict[str, tuple] = {}
# Bindings whose references were refused: the timer tries them again.
_refused: set[str] = set()
# One change at a time: the deployment that one binding drops can be the next of another.
_changes = asyncio.Lock()


@kopf.index(GROUP, VERSION, PLURAL)
async def gwb_deployments(
    uid: str | None, status: Mapping, meta: Mapping, **_kwargs: object
) -> None:
    """Learn all the deployments in use, which kopf does before the first handler."""
    if uid is None or meta.get("deletionTimestamp"):
        return
    namespace, name = meta["namespace"], meta["name"]
    _status_urls[uid] = f"/apis/{GROUP}/{VERSION}/namespaces/{namespace}/{PLURAL}/{name}/status"
    if held := _stored_deployments(status):
        _held.setdefault(uid, held)
        _leaving.setdefault(uid, set(status.get("leavingDeployments") or ()))


def _stored_deployments(status: Mapping) -> set[str]:
    held = set((status.get("actualState") or {}).get("heldDeployments") or ())
    if current := status.get("gatewayResourceId"):
        held.add(current)
    return held


async def _persist(uid: str, field: str, ids: list[str]) -> None:
    """Wait for Kubernetes before issuing DELETE. Kopf applies patch.status only on return."""
    transfer = field == "heldDeployments"
    fields: dict[str, object] = {"actualState": {field: ids}} if transfer else {field: ids}
    try:
        # Use kopf's authenticated client and guard against name reuse with the immutable UID.
        result = await api.patch(
            url=_status_urls[uid],
            headers={"Content-Type": "application/merge-patch+json"},
            payload={"metadata": {"uid": uid}, "status": fields},
            settings=kopf.OperatorSettings(),
            logger=logger,
        )
    except (errors.APIError, aiohttp.ClientError, TimeoutError):
        raise kopf.TemporaryError("Could not save GatewayBinding status", delay=30) from None
    stored = result.get("status", {})
    if transfer:
        stored = stored.get("actualState") or {}
    if result["metadata"]["uid"] != uid or stored.get(field) != ids:
        raise kopf.TemporaryError("GatewayBinding status was not retained", delay=30)


async def _set_leaving(uid: str, pending: set[str]) -> None:
    """Serialize writes with _changes so a deferred timer patch cannot erase a peer's work."""
    if pending != _leaving.get(uid, set()):
        await _persist(uid, "leavingDeployments", sorted(pending))
        _leaving[uid] = pending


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
    found: set[str] = {e["id"] for e in entries if e.get("api_name") == name and matches(e)}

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


async def _find_deployment(deployment_id: str) -> dict:
    """Read a deployment. It is empty when the deployment is gone."""
    try:
        return await cp_client.get_deployment(deployment_id)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 404:
            raise
    return {}


async def _deployed_tenant(deployment_id: str) -> str:
    """Tenant of the API of a deployment. It is not guessed when the deployment is gone."""
    deployment = await _find_deployment(deployment_id)
    tenant_id: str | None = (deployment.get("desired_state") or {}).get("tenant_id")
    if not tenant_id:
        raise kopf.PermanentError(f"Tenant of the deployment unknown: set the label {TENANT_LABEL}")
    return tenant_id


async def _find_removal(uid: str, catalog_id: str, gateway_id: str, api_ref: dict) -> str:
    """Find the deployment that a binding has for these references and that somebody removes.

    The ones that the binding left itself do not count, nor the one of a catalog entry
    that has taken this name or version since.
    """
    name, version = api_ref.get("name"), api_ref.get("version")
    for deployment_id in _held[uid] - _leaving.get(uid, set()):
        deployment = await _find_deployment(deployment_id)
        desired = deployment.get("desired_state") or {}
        if (
            deployment.get("sync_status") == "deleting"
            and deployment.get("api_catalog_id") == catalog_id
            and deployment.get("gateway_instance_id") == gateway_id
            and desired.get("api_name") == name
            and (not version or desired.get("version") == version)
        ):
            return deployment_id
    return ""


async def _deploy(
    spec: Mapping, labels: Mapping[str, str] | None, uid: str, old_id: str, retry: bool = False
) -> str:
    """Deploy the API of a binding on its gateway and return the deployment id.

    Without a tenant in the references, a binding stays in the one of its deployment:
    an API of another tenant can have the same name.
    """
    gateway = await _resolve_gateway(spec.get("gatewayRef", {}).get("name", "unknown"))
    tenant_id = _resolve_tenant(labels, gateway)
    if not tenant_id and old_id:
        tenant_id = await _deployed_tenant(old_id)
    if not tenant_id and retry:
        # An apiRef that several tenants had can now match the API of one of them.
        raise kopf.PermanentError(f"Not tried again without a tenant: set the label {TENANT_LABEL}")
    api_ref = spec.get("apiRef", {})
    catalog_id = await _resolve_catalog_id(api_ref, tenant_id)
    # A new request would cancel a removal that somebody asked for.
    if removed_id := await _find_removal(uid, catalog_id, gateway["id"], api_ref):
        return removed_id
    deployments = await cp_client.create_deployment(catalog_id, [gateway["id"]])
    return deployments[0].get("id", "") if deployments else ""


async def _redeploy(
    spec: Mapping,
    labels: Mapping[str, str] | None,
    uid: str,
    old_id: str,
    patch: kopf.Patch,
    retry: bool = False,
) -> str:
    """Move a binding to the deployment of its references and return the deployment id.

    ``retry`` is for an attempt that no change of the references asked for.

    The old deployment goes only after the new one is accepted. A retry is safe:
    the API returns the same deployment for the same API and gateway.
    """
    async with _changes:
        held = _held.setdefault(uid, set())
        if old_id:
            held.add(old_id)
        new_id = await _deploy(spec, labels, uid, old_id, retry)
        if not new_id:
            raise kopf.TemporaryError("Deployment not created", delay=30)
        held.add(new_id)
        transferring = len(held) > 1
        if transferring:
            # Also leave a fallback for kopf if the immediate write fails.
            ids = sorted(held)
            patch.status["actualState"] = {"heldDeployments": ids}
            await _persist(uid, "heldDeployments", ids)
        await _wait_for_removals(uid, new_id)
        await _release(uid, keep=new_id)
        if transferring:
            # Clear the checkpoint in the same patch that commits gatewayResourceId.
            patch.status["actualState"] = {"heldDeployments": []}
    _refused.discard(uid)
    return new_id


async def _route(deployment_id: str) -> tuple | None:
    """Gateway, tenant and API name of a deployment, which its other versions share."""
    if deployment_id not in _routes:
        deployment = await _find_deployment(deployment_id)
        desired = deployment.get("desired_state") or {}
        route = (
            deployment.get("gateway_instance_id"),
            desired.get("tenant_id"),
            desired.get("api_name"),
        )
        if not all(route):
            return None
        _routes[deployment_id] = route
    return _routes[deployment_id]


async def _sharing_route(uid: str, deployment_id: str) -> list[str]:
    """Other bindings with another version of the API of a deployment on its gateway."""
    route = await _route(deployment_id)
    others = [(other, set(held)) for other, held in _held.items() if other != uid]
    return [
        other for other, held in others if route and route in [await _route(one) for one in held]
    ]


async def _wait_for_removals(uid: str, new_id: str) -> None:
    """Make a binding wait for the versions of its API that its gateway still removes."""
    _removed.pop(new_id, None)  # deployed again
    pending = _leaving.get(uid, set()) - {new_id}
    if _removed and (route := await _route(new_id)):
        pending.update(removed for removed, taken in _removed.items() if taken == route)
    await _set_leaving(uid, pending)


async def _release(uid: str, keep: str = "") -> None:
    """Delete the other deployments of a binding, except those that another one uses.

    The removal can take the route of another version with it, so all the bindings that
    share this route send their deployment again.
    """
    for deployment_id in _held[uid] - {keep}:
        others = (held for other, held in _held.items() if other != uid)
        if not any(deployment_id in held for held in others):
            sharing = await _sharing_route(uid, deployment_id)
            for other in sharing:
                await _set_leaving(other, _leaving.get(other, set()) | {deployment_id})
            if keep:  # the removal can start without an answer
                await _set_leaving(uid, _leaving.get(uid, set()) | {deployment_id})
            await cp_client.delete_deployment(deployment_id)
            if route := _routes.pop(deployment_id, None):
                _removed[deployment_id] = route
        _held[uid].discard(deployment_id)


async def _finish_move(uid: str, deployment_id: str, forced: bool = False) -> str:
    """Send the deployment again after the end of a move and return the sync status.

    A gateway that names its routes after the API drops the new route together with
    the old deployment. It does it later: the API keeps the old one as deleting until
    the gateway confirms, so the timer calls this until then.

    A deployment that somebody removes is not sent, unless ``forced`` by another change.
    """
    async with _changes:
        return await _sync_after_removals(uid, deployment_id, forced)


async def _sync_after_removals(uid: str, deployment_id: str, forced: bool) -> str:
    leaving = set(_leaving.get(uid, ()))
    target = await _route(deployment_id) if leaving else None
    for previous in sorted(leaving):
        route = _removed.get(previous) or await _route(previous)
        if target and route and route != target:  # for example on another gateway
            _removed[previous] = route  # the binding can come back to it
            continue
        if (await _find_deployment(previous)).get("sync_status") == "deleting":
            return "syncing"
    if not forced and (await _find_deployment(deployment_id)).get("sync_status") == "deleting":
        return "deleting"
    await cp_client.force_sync_deployment(deployment_id)
    await _set_leaving(uid, set())
    for previous in leaving:
        if not target or _removed.get(previous) == target:
            _removed.pop(previous, None)
    return "synced"


def _unsettled(uid: str, deployment_id: str) -> bool:
    """Tell if the last move was refused, or stopped before its end."""
    return uid in _refused or bool(_held.get(uid, set()) - {deployment_id})


def _report(exc: Exception, uid: str, patch: kopf.Patch) -> None:
    """Write a refusal in the status, and remember one that kopf does not retry."""
    if isinstance(exc, kopf.PermanentError):
        _refused.add(uid)
    patch.status["syncStatus"] = "error"
    patch.status["syncError"] = str(exc)


def _target(body: Mapping) -> tuple:
    """What a deployment depends on in a binding."""
    spec = body.get("spec") or {}
    labels = (body.get("metadata") or {}).get("labels") or {}
    return spec.get("apiRef"), spec.get("gatewayRef"), labels.get(TENANT_LABEL)


@kopf.on.create(GROUP, VERSION, PLURAL)
async def on_gwb_create(
    spec: Mapping,
    name: str | None,
    namespace: str | None,
    patch: kopf.Patch,
    status: Mapping | None = None,
    labels: Mapping[str, str] | None = None,
    uid: str | None = "",
    **_kwargs: object,
) -> dict:
    """Create deployment in CP API when a GatewayBinding is created."""
    assert uid is not None
    start = time.monotonic()
    logger.info("GWB create started")

    try:
        await cp_client.connect()
        patch.status["gatewayResourceId"] = await _redeploy(spec, labels, uid, "", patch)
        patch.status["syncStatus"] = "synced"
        patch.status["syncAttempts"] = 1
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        patch.status["syncError"] = ""
        RESOURCES_MANAGED.labels(kind="gwb").inc()
        record_reconciliation("gwb", "create", "success", time.monotonic() - start)
        return {"message": "GatewayBinding deployed"}

    except (kopf.TemporaryError, kopf.PermanentError) as exc:
        _report(exc, uid, patch)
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
    spec: Mapping,
    old: Mapping | None,
    new: Mapping | None,
    name: str | None,
    namespace: str | None,
    status: Mapping,
    diff: object,
    patch: kopf.Patch,
    labels: Mapping[str, str] | None = None,
    uid: str | None = "",
    **_kwargs: object,
) -> dict:
    """Move the deployment when a reference changes, and force its sync."""
    assert uid is not None
    start = time.monotonic()
    deployment_id = status.get("gatewayResourceId", "")
    old, new = old or {}, new or {}
    new_target = _target(old) != _target(new)
    moved = new_target or _unsettled(uid, deployment_id)
    if old.get("spec", {}) == new.get("spec", {}) and not moved:
        logger.debug("GWB update skipped")
        return {"message": "GatewayBinding update skipped"}

    if not deployment_id and not moved:
        logger.warning("GWB update pending")
        raise kopf.TemporaryError("Missing gatewayResourceId", delay=15)

    logger.info("GWB update started")

    try:
        await cp_client.connect()
        if moved:
            new_id = await _redeploy(spec, labels, uid, deployment_id, patch, retry=not new_target)
            if not deployment_id:
                RESOURCES_MANAGED.labels(kind="gwb").inc()
            deployment_id = new_id
            patch.status["gatewayResourceId"] = deployment_id
        sync_status = await _finish_move(uid, deployment_id, forced=not moved)
        if sync_status != "synced" and not moved:  # the other changes do not wait
            await cp_client.force_sync_deployment(deployment_id)

        patch.status["syncStatus"] = sync_status
        patch.status["syncAttempts"] = (status.get("syncAttempts") or 0) + 1
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        patch.status["syncError"] = ""
        record_reconciliation("gwb", "update", "success", time.monotonic() - start)
        return {"message": "GatewayBinding re-synced"}

    except (kopf.TemporaryError, kopf.PermanentError) as exc:
        _report(exc, uid, patch)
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
    spec: Mapping,
    name: str | None,
    namespace: str | None,
    status: Mapping,
    uid: str | None = "",
    **_kwargs: object,
) -> None:
    """Delete deployment from CP API when CRD is deleted."""
    assert uid is not None
    start = time.monotonic()
    stored = _stored_deployments(status)
    logger.info("GWB delete started")

    _refused.discard(uid)
    if not stored and not _held.get(uid):
        _status_urls.pop(uid, None)
        logger.info("GWB delete skipped")
        return

    try:
        await cp_client.connect()
        async with _changes:
            _held.setdefault(uid, set()).update(stored)
            await _release(uid)
            del _held[uid]
            _status_urls.pop(uid, None)
            _leaving.pop(uid, None)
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
    spec: Mapping,
    status: Mapping,
    name: str | None,
    namespace: str | None,
    patch: kopf.Patch,
    labels: Mapping[str, str] | None = None,
    uid: str | None = "",
    **_kwargs: object,
) -> None:
    """Reconcile existing GatewayBindings on operator startup."""
    assert uid is not None
    start = time.monotonic()
    deployment_id = status.get("gatewayResourceId", "")
    sync_status = status.get("syncStatus", "unknown")
    logger.info("GWB resume started")

    try:
        await cp_client.connect()

        if deployment_id and sync_status != "error" and not _unsettled(uid, deployment_id):
            # Verify deployment still exists
            dep = await _find_deployment(deployment_id)
            if dep:
                patch.status["syncStatus"] = dep.get("sync_status", sync_status)
            else:
                logger.warning("GWB resume status=404")
                _held.get(uid, set()).discard(deployment_id)
                new_id = await _redeploy(spec, labels, uid, "", patch, retry=True)
                patch.status["gatewayResourceId"] = new_id
                patch.status["syncStatus"] = await _finish_move(uid, new_id)
        else:
            # No deployment yet, or not the one that the binding asks for
            new_id = await _redeploy(spec, labels, uid, deployment_id, patch, retry=True)
            patch.status["gatewayResourceId"] = new_id
            patch.status["syncStatus"] = await _finish_move(uid, new_id)

        patch.status["syncError"] = ""
        patch.status["lastSyncAttempt"] = datetime.now(UTC).isoformat()
        RESOURCES_MANAGED.labels(kind="gwb").inc()
        record_reconciliation("gwb", "resume", "success", time.monotonic() - start)

    except (kopf.TemporaryError, kopf.PermanentError) as exc:
        _report(exc, uid, patch)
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
    spec: Mapping,
    status: Mapping,
    name: str | None,
    namespace: str | None,
    patch: kopf.Patch,
    labels: Mapping[str, str] | None = None,
    uid: str | None = "",
    **_kwargs: object,
) -> None:
    """Periodic sync check and auto-remediation for GatewayBinding resources."""
    assert uid is not None
    start = time.monotonic()
    deployment_id = status.get("gatewayResourceId", "")
    unsettled = _unsettled(uid, deployment_id)
    if not deployment_id and not unsettled:
        logger.debug("GWB timer skipped")
        return

    previous_sync = status.get("syncStatus", "unknown")

    try:
        await cp_client.connect()
        if unsettled:
            new_id = await _redeploy(spec, labels, uid, deployment_id, patch, retry=True)
            if not deployment_id:
                RESOURCES_MANAGED.labels(kind="gwb").inc()
            patch.status["gatewayResourceId"] = deployment_id = new_id
        moving = unsettled or bool(_leaving.get(uid))
        if moving and (sync_status := await _finish_move(uid, deployment_id)) != "synced":
            patch.status["syncStatus"] = sync_status
            patch.status["syncError"] = ""
            record_reconciliation("gwb", "timer", "success", time.monotonic() - start)
            return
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

    except (kopf.TemporaryError, kopf.PermanentError) as exc:
        # Not raised: a permanent error would stop the timer of this binding.
        _report(exc, uid, patch)
        record_reconciliation("gwb", "timer", "error", time.monotonic() - start)
    except (httpx.HTTPStatusError, httpx.RequestError) as exc:
        msg = log_failure(logger.warning, "GWB Timer sync check", exc)
        patch.status["syncError"] = msg
        record_reconciliation("gwb", "timer", "error", time.monotonic() - start)
    finally:
        await cp_client.close()
