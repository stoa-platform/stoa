# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Control plane with the catalog limits of the real one, behind the HTTP client."""

import json
import re
from pathlib import Path

import httpx

BASE_URL = "http://localhost:8000"
SNAPSHOT = Path(__file__).parents[2] / "control-plane-api" / "openapi-snapshot.json"
ROUTES = [
    (method.upper(), re.compile(re.sub(r"\{\w+\}", "[^/]+", path)), operation)
    for path, operations in json.loads(SNAPSHOT.read_text())["paths"].items()
    for method, operation in operations.items()
]


def assert_in_contract(request: httpx.Request) -> None:
    """Fail on a route or a query parameter that the API does not publish."""
    for method, path, operation in ROUTES:
        if method == request.method and path.fullmatch(request.url.path):
            known = {parameter["name"] for parameter in operation.get("parameters", [])}
            assert set(request.url.params) <= known, f"unknown parameter in {request.url}"
            return
    raise AssertionError(f"{request.method} {request.url.path} is not in the API contract")


class FakeControlPlane:
    def __init__(self) -> None:
        self.gateways: list[dict] = []
        self.apis: list[dict] = []
        self.deployments: dict[str, dict] = {}
        self.calls: list[str] = []
        self.failures: list[str] = []
        # Like a Kong: what it serves has the name of the API, without its version.
        self.served: dict[str, str] = {}
        self.slow_gateway = False  # keeps a deleted deployment until drop_deleted()

    def add_gateway(self, name: str, tenant_id: str | None = None) -> None:
        self.gateways.append({"id": f"id-{name}", "name": name, "tenant_id": tenant_id})

    def add_api(
        self, tenant_id: str, name: str, version: str = "1.0.0", status="ready", display_name=None
    ) -> str:
        slug = f"{name}-{version}".lower().replace(" ", "-")
        catalog_id = f"{tenant_id}.{slug}"
        self.apis.append(
            {
                "id": catalog_id,
                "api_id": slug,
                "api_name": name,
                "display_name": display_name or name,
                "tenant_id": tenant_id,
                "version": version,
                "status": status,
            }
        )
        return catalog_id

    @staticmethod
    def _served_name(deployment_id: str) -> str:
        api, gateway = deployment_id.split("@")
        return f"{api.rsplit('-', 1)[0]}@{gateway}"

    def drop_deleted(self) -> None:
        """The gateway removes what was deleted, by name, and confirms it."""
        for deployment_id, deployment in list(self.deployments.items()):
            if deployment["sync_status"] == "deleting":
                self.served.pop(self._served_name(deployment_id), None)
                del self.deployments[deployment_id]

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert_in_contract(request)
        call = f"{request.method} {request.url.path}"
        self.calls.append(call)
        for failure in self.failures:
            if failure in call:
                self.failures.remove(failure)
                return httpx.Response(503)
        path, params = request.url.path, request.url.params
        if path == "/v1/admin/gateways":
            return httpx.Response(200, json={"items": self.gateways, "total": len(self.gateways)})
        if path == "/v1/admin/deployments/catalog-entries":
            ready = [api for api in self.apis if api["status"] != "draft"]
            return httpx.Response(200, json=sorted(ready, key=lambda a: a["api_name"])[:200])
        if path == "/v1/admin/catalog/apis":
            return httpx.Response(200, json=self._catalog_page(params))
        if match := re.fullmatch(r"/v1/tenants/([^/]+)/apis/([^/]+)/lifecycle", path):
            for api in self.apis:
                if (api["tenant_id"], api["api_id"]) == match.groups():
                    return httpx.Response(200, json={**api, "catalog_id": api["id"]})
            return httpx.Response(404)
        return self._deployments(request)

    def _catalog_page(self, params: httpx.QueryParams) -> dict:
        page, size = int(params.get("page", 1)), int(params.get("page_size", 100))
        assert size <= 500
        tenant = params.get("tenant_id")
        apis = [api for api in self.apis if tenant in (None, api["tenant_id"])]
        items = [
            {**api, "id": api["api_id"], "name": api["api_id"]}
            for api in sorted(apis, key=lambda a: a["api_name"])
        ]
        for item in items:
            del item["api_id"], item["api_name"]
        chunk = items[(page - 1) * size : page * size]
        return {"items": chunk, "total": len(items), "page": page, "page_size": size}

    def _deployments(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/admin/deployments":
            body = json.loads(request.content)
            deployment_id = f"{body['api_catalog_id']}@{body['gateway_instance_ids'][0]}"
            # The real API also answers with the same row for the same API and gateway.
            tenant_id = body["api_catalog_id"].split(".")[0]
            deployment = {
                "id": deployment_id,
                "sync_status": "synced",
                "desired_state": {"tenant_id": tenant_id},
            }
            deployment = self.deployments.setdefault(deployment_id, deployment)
            deployment["sync_status"] = "synced"  # also one that was being deleted
            self.served[self._served_name(deployment_id)] = deployment_id
            return httpx.Response(201, json=[deployment])
        deployment_id = request.url.path.removeprefix("/v1/admin/deployments/").removesuffix(
            "/sync"
        )
        if deployment_id not in self.deployments:
            return httpx.Response(404)
        if request.method == "DELETE":
            self.deployments[deployment_id]["sync_status"] = "deleting"
            if not self.slow_gateway:
                self.drop_deleted()
            return httpx.Response(204)
        deleting = self.deployments[deployment_id]["sync_status"] == "deleting"
        if request.method == "POST" and not deleting:
            self.served[self._served_name(deployment_id)] = deployment_id
        api, gateway = deployment_id.split("@")
        deployment = self.deployments[deployment_id]
        desired = {**deployment.get("desired_state", {}), "api_name": api.rsplit("-", 1)[0]}
        return httpx.Response(
            200, json={**deployment, "gateway_instance_id": gateway, "desired_state": desired}
        )
