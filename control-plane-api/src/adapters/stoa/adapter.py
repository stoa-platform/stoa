"""STOA Gateway adapter — implements GatewayAdapterInterface.

Calls the Rust stoa-gateway admin API at /admin/* to manage
API routes, policies, and health checks. Uses httpx.AsyncClient
for async HTTP communication.

The stoa-gateway stores routes and policies in-memory; the Control
Plane is the source of truth and re-syncs on gateway restart via
the sync engine's drift detection.
"""

import logging
from typing import Any
from urllib.parse import quote

import httpx

from ..gateway_adapter_interface import AdapterResult, GatewayAdapterInterface
from . import mappers

logger = logging.getLogger(__name__)

_NOT_SUPPORTED = "Not supported by STOA gateway"


def _contract_path(key: str) -> str:
    return f"/admin/contracts/{quote(key, safe=':')}"


def _write_error(resp: httpx.Response) -> str:
    if resp.status_code in (412, 428):
        return (
            f"HTTP {resp.status_code}, the contract changed on the gateway since it was read; check it, then try again"
        )
    return f"HTTP {resp.status_code}"


def _same_contract(before: httpx.Response, after: httpx.Response) -> bool:
    if before.status_code != after.status_code:
        return False
    if before.status_code != 200 or before.content == after.content:
        return True
    try:
        contracts = [resp.json() for resp in (before, after)]
    except ValueError:
        return False
    # The gateway returns required_policies in an order that varies between writes.
    for contract in contracts:
        contract["required_policies"] = sorted(contract.get("required_policies") or [])
    return contracts[0] == contracts[1]


class StoaGatewayAdapter(GatewayAdapterInterface):
    """STOA Gateway implementation of the Gateway Adapter.

    Communicates with the Rust stoa-gateway via its admin API
    (bearer-token authenticated). All methods are idempotent.
    """

    def __init__(self, config: dict | None = None):
        super().__init__(config=config)
        self._base_url = (config or {}).get("base_url", "http://localhost:8080")
        auth_config = (config or {}).get("auth_config", {})
        self._admin_token = auth_config.get("admin_token", "") if isinstance(auth_config, dict) else ""
        if not self._admin_token:
            logger.warning(
                "StoaGatewayAdapter: no admin_token in auth_config for %s — admin API calls will fail with 401",
                self._base_url,
            )
        self._client: httpx.AsyncClient | None = None

    @property
    def _http(self) -> httpx.AsyncClient:
        """Return the connected HTTP client, raising if not connected."""
        if self._client is None:
            raise RuntimeError("StoaGatewayAdapter not connected — call connect() first")
        return self._client

    # --- Lifecycle ---

    async def health_check(self) -> AdapterResult:
        try:
            client = self._client or httpx.AsyncClient(
                base_url=self._base_url,
                headers=self._auth_headers(),
                timeout=10.0,
            )
            resp = await client.get("/admin/health")
            if self._client is None:
                await client.aclose()

            if resp.status_code == 200:
                data = resp.json()
                return AdapterResult(success=True, data=data)
            body = resp.text.strip() or "(empty response)"
            return AdapterResult(
                success=False,
                error=f"Health check failed: HTTP {resp.status_code} — {body}",
            )
        except Exception as e:
            return AdapterResult(success=False, error=str(e))

    async def connect(self) -> None:
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers=self._auth_headers(),
            timeout=30.0,
        )

    async def disconnect(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    # --- APIs ---

    async def sync_api(self, api_spec: dict, tenant_id: str, auth_token: str | None = None) -> AdapterResult:
        try:
            payload = mappers.map_api_spec_to_stoa(api_spec, tenant_id)
            resp = await self._http.post("/admin/apis", json=payload)

            if resp.status_code in (200, 201):
                data = resp.json()
                return AdapterResult(
                    success=True,
                    resource_id=data.get("id", payload.get("id", "")),
                    data={"spec_hash": payload.get("spec_hash", "")},
                )
            body = resp.text[:500] if resp.text else "(empty response)"
            return AdapterResult(success=False, error=f"sync_api failed: HTTP {resp.status_code} — {body}")
        except Exception as e:
            error_msg = str(e) or f"{type(e).__name__}: (no details)"
            logger.warning("sync_api exception for tenant %s: [%s] %s", tenant_id, type(e).__name__, error_msg)
            return AdapterResult(success=False, error=error_msg)

    async def delete_api(self, api_id: str, auth_token: str | None = None) -> AdapterResult:
        try:
            resp = await self._http.delete(f"/admin/apis/{api_id}")
            if resp.status_code in (200, 204):
                return AdapterResult(success=True, resource_id=api_id)
            if resp.status_code == 404:
                # Already deleted — idempotent
                return AdapterResult(success=True, resource_id=api_id)
            return AdapterResult(success=False, error=f"delete_api failed: HTTP {resp.status_code}")
        except Exception as e:
            return AdapterResult(success=False, error=str(e))

    async def list_apis(self, auth_token: str | None = None) -> list[dict]:
        try:
            resp = await self._http.get("/admin/apis")
            if resp.status_code == 200:
                return resp.json()
            return []
        except Exception:
            return []

    # --- Policies ---

    async def upsert_policy(self, policy_spec: dict, auth_token: str | None = None) -> AdapterResult:
        try:
            payload = mappers.map_policy_to_stoa(policy_spec)
            resp = await self._http.post("/admin/policies", json=payload)

            if resp.status_code in (200, 201):
                data = resp.json()
                return AdapterResult(
                    success=True,
                    resource_id=data.get("id", payload.get("id", "")),
                    data=data,
                )
            return AdapterResult(
                success=False,
                error=f"upsert_policy failed: HTTP {resp.status_code} — {resp.text}",
            )
        except Exception as e:
            return AdapterResult(success=False, error=str(e))

    async def delete_policy(self, policy_id: str, auth_token: str | None = None) -> AdapterResult:
        try:
            resp = await self._http.delete(f"/admin/policies/{policy_id}")
            if resp.status_code in (200, 204):
                return AdapterResult(success=True, resource_id=policy_id)
            if resp.status_code == 404:
                return AdapterResult(success=True, resource_id=policy_id)
            return AdapterResult(success=False, error=f"delete_policy failed: HTTP {resp.status_code}")
        except Exception as e:
            return AdapterResult(success=False, error=str(e))

    async def list_policies(self, auth_token: str | None = None) -> list[dict]:
        try:
            resp = await self._http.get("/admin/policies")
            if resp.status_code == 200:
                return resp.json()
            return []
        except Exception:
            return []

    # --- Applications (CAB-1121 Phase 3) ---

    async def provision_application(self, app_spec: dict, auth_token: str | None = None) -> AdapterResult:
        """Provision a consumer application on stoa-gateway.

        1. Register/update the API route via sync_api
        2. Push rate-limit policy if plan quotas are present
        3. Return the API route ID as resource_id
        """
        try:
            tenant_id = app_spec.get("tenant_id", "")

            # Step 1: Register the API route
            route_spec = mappers.map_app_spec_to_route(app_spec)
            sync_result = await self.sync_api(route_spec, tenant_id, auth_token=auth_token)

            if not sync_result.success:
                return AdapterResult(
                    success=False,
                    error=f"sync_api failed: {sync_result.error}",
                )

            api_route_id = sync_result.resource_id or app_spec.get("api_id", "")

            # Step 2: Push rate-limit policy if plan has quotas
            policy_spec = mappers.map_quota_to_policy(app_spec, app_spec.get("subscription_id", ""))
            if policy_spec:
                policy_result = await self.upsert_policy(policy_spec, auth_token=auth_token)
                if not policy_result.success:
                    logger.warning(
                        "Rate-limit policy push failed for %s: %s",
                        app_spec.get("subscription_id"),
                        policy_result.error,
                    )

            return AdapterResult(success=True, resource_id=api_route_id)

        except Exception as e:
            return AdapterResult(success=False, error=str(e))

    async def update_quota_policy(
        self, app_spec: dict, subscription_id: str, auth_token: str | None = None
    ) -> AdapterResult:
        """Push updated quota/rate-limit policy after plan change or manual reset (CAB-1121 Phase 4)."""
        try:
            policy_spec = mappers.map_quota_to_policy(app_spec, subscription_id)
            if not policy_spec:
                return AdapterResult(success=True, data={"detail": "No quota policy needed"})
            return await self.upsert_policy(policy_spec, auth_token=auth_token)
        except Exception as e:
            return AdapterResult(success=False, error=str(e))

    async def deprovision_application(self, app_id: str, auth_token: str | None = None) -> AdapterResult:
        """Deprovision a consumer application from stoa-gateway.

        1. Delete the rate-limit policy for this subscription
        2. Return success (route is kept — other subscriptions may reference it)
        """
        try:
            # The app_id for STOA adapter is the API route ID.
            # Policy cleanup is handled by _cleanup_rate_limit_policy in provisioning_service.
            # Here we just confirm the deprovision.
            return AdapterResult(success=True, resource_id=app_id)
        except Exception as e:
            return AdapterResult(success=False, error=str(e))

    async def list_applications(self, auth_token: str | None = None) -> list[dict]:
        return []

    # --- UAC Contracts (CAB-1299) ---

    async def _write_contract(self, method: str, url: str, path: str, **kwargs: Any) -> httpx.Response:
        """Write a contract only if nobody changed it since it was read (CAB-3313).

        The gateway answers 412 when the entity tag differs and 428 when it wants
        one. A restarted gateway or another replica gives new tags to the same
        contract, so retry once if the content is the same. Never replace a
        change made in between: return the refusal to the caller.
        """

        async def write(current: httpx.Response) -> httpx.Response:
            if current.status_code == 404:
                headers = {"If-None-Match": "*"}
            else:
                # Gateways without entity tags get an unconditional write, as before.
                etag = current.headers.get("ETag")
                headers = {"If-Match": etag} if etag else {}
            return await self._http.request(method, url, headers=headers, **kwargs)

        current = await self._http.get(path)
        if current.status_code not in (200, 404) or (method == "DELETE" and current.status_code == 404):
            return current
        resp = await write(current)
        if resp.status_code in (412, 428):
            again = await self._http.get(path)
            if method == "DELETE" and again.status_code == 404:
                return again
            if _same_contract(current, again):
                return await write(again)
        return resp

    async def deploy_contract(self, contract_spec: dict, auth_token: str | None = None) -> AdapterResult:
        """Deploy a UAC contract to the gateway.

        Posts the full contract spec to /admin/contracts. The gateway
        generates REST routes and MCP tools from the contract endpoints.
        """
        try:
            payload = mappers.map_uac_to_stoa_contract(contract_spec)
            path = _contract_path(f"{payload['tenant_id']}:{payload['name']}")
            resp = await self._write_contract("POST", "/admin/contracts", path, json=payload)

            if resp.status_code in (200, 201):
                data = resp.json()
                return AdapterResult(
                    success=True,
                    resource_id=data.get("name", payload.get("name", "")),
                    data=data,
                )
            return AdapterResult(
                success=False,
                error=f"deploy_contract failed: {_write_error(resp)} — {resp.text}",
            )
        except Exception as e:
            return AdapterResult(success=False, error=str(e))

    async def serves_contract(self, tenant_id: str, name: str) -> bool:
        """Tell whether the gateway serves a contract. Raise if the answer is not certain.

        Read the list: a 404 on the contract itself could also mean a wrong key or a wrong address.
        """
        resp = await self._http.get("/admin/contracts")
        if resp.status_code != 200 or not isinstance(contracts := resp.json(), list):
            raise ValueError(f"no list of contracts in the answer, HTTP {resp.status_code}")
        return any(contract["tenant_id"] == tenant_id and contract["name"] == name for contract in contracts)

    async def delete_contract(self, contract_name: str, auth_token: str | None = None) -> AdapterResult:
        """Delete a UAC contract from the gateway.

        Deletes the contract and cascades removal of generated routes and tools.
        contract_name is the tenant:name key. A missing contract counts as deleted, so refuse any other form.
        """
        tenant_id, _, name = contract_name.partition(":")
        if not tenant_id or not name:
            return AdapterResult(success=False, error="delete_contract failed: the key must be tenant:name")
        try:
            path = _contract_path(contract_name)
            resp = await self._write_contract("DELETE", path, path)
            if resp.status_code in (200, 204):
                return AdapterResult(success=True, resource_id=contract_name)
            if resp.status_code == 404:
                return AdapterResult(success=True, resource_id=contract_name)
            return AdapterResult(
                success=False,
                error=f"delete_contract failed: {_write_error(resp)}",
            )
        except Exception as e:
            return AdapterResult(success=False, error=str(e))

    # --- Consumer Credentials (CAB-1432) ---

    async def sync_consumer_credentials(self, mappings: list[dict]) -> AdapterResult:
        """Push per-consumer backend credentials to the gateway.

        Each mapping should contain: route_id, consumer_id, auth_type,
        header_name, header_value.
        """
        errors: list[str] = []
        synced = 0
        for mapping in mappings:
            try:
                resp = await self._http.post("/admin/consumer-credentials", json=mapping)
                if resp.status_code in (200, 201):
                    synced += 1
                else:
                    errors.append(
                        f"consumer_credential {mapping.get('consumer_id')}@{mapping.get('route_id')}: "
                        f"HTTP {resp.status_code}"
                    )
            except Exception as e:
                errors.append(
                    f"consumer_credential {mapping.get('consumer_id')}@{mapping.get('route_id')}: {e}"
                )
        if errors:
            return AdapterResult(
                success=False,
                error=f"Synced {synced}/{len(mappings)}. Errors: {'; '.join(errors)}",
                data={"synced": synced, "total": len(mappings)},
            )
        return AdapterResult(success=True, data={"synced": synced, "total": len(mappings)})

    # --- Auth / OIDC (not supported by stoa-gateway) ---

    async def upsert_auth_server(self, auth_spec: dict, auth_token: str | None = None) -> AdapterResult:
        return AdapterResult(success=False, error=_NOT_SUPPORTED)

    async def upsert_strategy(self, strategy_spec: dict, auth_token: str | None = None) -> AdapterResult:
        return AdapterResult(success=False, error=_NOT_SUPPORTED)

    async def upsert_scope(self, scope_spec: dict, auth_token: str | None = None) -> AdapterResult:
        return AdapterResult(success=False, error=_NOT_SUPPORTED)

    # --- Aliases (not supported by stoa-gateway) ---

    async def upsert_alias(self, alias_spec: dict, auth_token: str | None = None) -> AdapterResult:
        return AdapterResult(success=False, error=_NOT_SUPPORTED)

    # --- Configuration (not supported by stoa-gateway) ---

    async def apply_config(self, config_spec: dict, auth_token: str | None = None) -> AdapterResult:
        return AdapterResult(success=False, error=_NOT_SUPPORTED)

    # --- Backup (not supported by stoa-gateway) ---

    async def export_archive(self, auth_token: str | None = None) -> bytes:
        return b""

    # --- Internal helpers ---

    def _auth_headers(self) -> dict:
        """Build auth headers for admin API requests."""
        headers = {}
        if self._admin_token:
            headers["Authorization"] = f"Bearer {self._admin_token}"
        return headers
