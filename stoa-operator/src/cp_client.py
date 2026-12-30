"""Control Plane API client for the operator."""

import logging
import time
from typing import Any, cast
from urllib.parse import quote

import httpx

from src.config import settings
from src.metrics import record_cp_api_call

logger = logging.getLogger(__name__)

# Route templates for the metric endpoint label (CAB-3115).
_GATEWAY = "/v1/admin/gateways/{gateway_id}"
_GATEWAY_HEALTH = "/v1/admin/gateways/{gateway_id}/health"
_DEPLOYMENT = "/v1/admin/deployments/{deployment_id}"
_DEPLOYMENT_SYNC = "/v1/admin/deployments/{deployment_id}/sync"
_API_LIFECYCLE = "/v1/tenants/{tenant_id}/apis/{api_id}/lifecycle"

# Entries that GET /v1/admin/deployments/catalog-entries returns at most, without a next page.
CATALOG_ENTRIES_LIMIT = 200


class ControlPlaneClient:
    """Async HTTP client for the STOA Control Plane API."""

    def __init__(self, base_url: str, api_key: str) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._client: httpx.AsyncClient | None = None
        self._users = 0

    async def connect(self) -> None:
        self._users += 1
        if self._client is not None:
            return
        headers: dict[str, str] = {}
        if self._api_key:
            headers["X-Operator-Key"] = self._api_key
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers=headers,
            timeout=30.0,
        )
        logger.info("CP API client connected to %s", self._base_url)

    async def close(self) -> None:
        self._users = max(0, self._users - 1)
        if self._users == 0 and self._client is not None:
            await self._client.aclose()
            self._client = None
            logger.info("CP API client closed")

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            msg = "Client not connected — call connect() first"
            raise RuntimeError(msg)
        return self._client

    async def _request(
        self,
        method: str,
        path: str,
        *,
        endpoint: str | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        """Send an HTTP request and record metrics.

        ``endpoint`` is the route template used as the metric label, so that
        resource IDs in ``path`` do not create one series per resource.
        """
        start = time.monotonic()
        resp = await self.client.request(method, path, **kwargs)
        duration = time.monotonic() - start
        record_cp_api_call(method, endpoint or path, str(resp.status_code), duration)
        return resp

    # --- Gateway Instance methods ---

    async def register_gateway(self, data: dict[str, Any]) -> dict[str, Any]:
        resp = await self._request("POST", "/v1/admin/gateways", json=data)
        resp.raise_for_status()
        return cast(dict[str, Any], resp.json())

    async def get_gateway(self, gateway_id: str) -> dict[str, Any]:
        resp = await self._request("GET", f"/v1/admin/gateways/{gateway_id}", endpoint=_GATEWAY)
        resp.raise_for_status()
        return cast(dict[str, Any], resp.json())

    async def update_gateway(self, gateway_id: str, data: dict[str, Any]) -> dict[str, Any]:
        resp = await self._request(
            "PUT", f"/v1/admin/gateways/{gateway_id}", endpoint=_GATEWAY, json=data
        )
        resp.raise_for_status()
        return cast(dict[str, Any], resp.json())

    async def delete_gateway(self, gateway_id: str) -> None:
        resp = await self._request("DELETE", f"/v1/admin/gateways/{gateway_id}", endpoint=_GATEWAY)
        if resp.status_code == 404:
            logger.info("Gateway %s already deleted (404), treating as success", gateway_id)
            return
        resp.raise_for_status()

    async def _list_pages(self, path: str, **params: Any) -> list[dict[str, Any]]:
        """Read every page of a list."""
        items: list[dict[str, Any]] = []
        page = 1
        resp = await self._request("GET", path, params=params or None)
        while True:
            resp.raise_for_status()
            data = resp.json()
            found = data.get("items", [])
            items.extend(found)

            total = data.get("total")
            page_size = data.get("page_size")
            if not found or total is None or not page_size or len(items) >= total:
                return items

            page += 1
            resp = await self._request(
                "GET", path, params={**params, "page": page, "page_size": page_size}
            )

    async def list_gateways(self) -> list[dict[str, Any]]:
        return await self._list_pages("/v1/admin/gateways")

    async def health_check_gateway(self, gateway_id: str) -> dict[str, Any]:
        resp = await self._request(
            "POST", f"/v1/admin/gateways/{gateway_id}/health", endpoint=_GATEWAY_HEALTH
        )
        resp.raise_for_status()
        return cast(dict[str, Any], resp.json())

    async def get_gateway_by_name(self, name: str) -> dict[str, Any] | None:
        """Find a gateway by name (client-side filter)."""
        gateways = await self.list_gateways()
        for gw in gateways:
            if gw.get("name") == name:
                return gw
        return None

    # --- Deployment methods ---

    async def create_deployment(
        self, api_catalog_id: str, gateway_instance_ids: list[str]
    ) -> list[dict[str, Any]]:
        resp = await self._request(
            "POST",
            "/v1/admin/deployments",
            json={"api_catalog_id": api_catalog_id, "gateway_instance_ids": gateway_instance_ids},
        )
        resp.raise_for_status()
        return cast(list[dict[str, Any]], resp.json())

    async def get_deployment(self, deployment_id: str) -> dict[str, Any]:
        resp = await self._request(
            "GET", f"/v1/admin/deployments/{deployment_id}", endpoint=_DEPLOYMENT
        )
        resp.raise_for_status()
        return cast(dict[str, Any], resp.json())

    async def delete_deployment(self, deployment_id: str) -> None:
        resp = await self._request(
            "DELETE", f"/v1/admin/deployments/{deployment_id}", endpoint=_DEPLOYMENT
        )
        if resp.status_code == 404:
            logger.info("Deployment %s already deleted (404), treating as success", deployment_id)
            return
        resp.raise_for_status()

    async def force_sync_deployment(self, deployment_id: str) -> dict[str, Any]:
        resp = await self._request(
            "POST", f"/v1/admin/deployments/{deployment_id}/sync", endpoint=_DEPLOYMENT_SYNC
        )
        resp.raise_for_status()
        return cast(dict[str, Any], resp.json())

    async def get_catalog_entries(self) -> list[dict[str, Any]]:
        """List the deployable APIs. The answer stops at CATALOG_ENTRIES_LIMIT entries."""
        resp = await self._request("GET", "/v1/admin/deployments/catalog-entries")
        resp.raise_for_status()
        return cast(list[dict[str, Any]], resp.json())

    async def list_catalog_apis(self, tenant_id: str | None = None) -> list[dict[str, Any]]:
        """List every API of the catalog. ``id`` is unique in a tenant, not in the catalog."""
        params: dict[str, Any] = {"page_size": 500}
        if tenant_id:
            params["tenant_id"] = tenant_id
        return await self._list_pages("/v1/admin/catalog/apis", **params)

    async def get_api_lifecycle(self, tenant_id: str, api_id: str) -> dict[str, Any]:
        resp = await self._request(
            "GET",
            f"/v1/tenants/{quote(tenant_id, safe='')}/apis/{quote(api_id, safe='')}/lifecycle",
            endpoint=_API_LIFECYCLE,
        )
        resp.raise_for_status()
        return cast(dict[str, Any], resp.json())


cp_client = ControlPlaneClient(
    base_url=settings.CP_API_URL,
    api_key=settings.CP_API_KEY,
)
