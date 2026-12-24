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

    def add_gateway(self, name: str, tenant_id: str | None = None) -> None:
        self.gateways.append({"id": f"id-{name}", "name": name, "tenant_id": tenant_id})

    def add_api(self, tenant_id: str, name: str, version: str = "1.0.0", status="ready") -> str:
        slug = f"{name}-{version}".lower().replace(" ", "-")
        catalog_id = f"{tenant_id}/{slug}"
        self.apis.append(
            {
                "id": catalog_id,
                "api_id": slug,
                "api_name": name,
                "tenant_id": tenant_id,
                "version": version,
                "status": status,
            }
        )
        return catalog_id

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert_in_contract(request)
        self.calls.append(f"{request.method} {request.url.path}")
        path = request.url.path
        if path == "/v1/admin/gateways":
            return httpx.Response(200, json={"items": self.gateways, "total": len(self.gateways)})
        if path == "/v1/admin/deployments/catalog-entries":
            ready = [api for api in self.apis if api["status"] != "draft"]
            return httpx.Response(200, json=sorted(ready, key=lambda a: a["api_name"])[:200])
        return self._deployments(request)

    def _deployments(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/v1/admin/deployments"
        body = json.loads(request.content)
        gateway_id = body["gateway_instance_ids"][0]
        deployment_id = f"{body['api_catalog_id']}@{gateway_id}"
        self.deployments[deployment_id] = {"id": deployment_id, "sync_status": "pending"}
        return httpx.Response(201, json=[self.deployments[deployment_id]])
