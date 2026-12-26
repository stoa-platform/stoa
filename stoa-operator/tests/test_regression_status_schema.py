# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""The CRDs must keep every status field that the handlers write.

Kubernetes silently drops the fields that a schema does not declare, and refuses
the whole status when one value is invalid. FakePatch accepts everything.

Set STOA_TEST_KUBECONFIG to the kubeconfig of a disposable cluster to send the same
statuses to its API server. That test installs the CRDs in the cluster.
"""

import json
import os
import subprocess
from pathlib import Path

import httpx
import kopf
import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker
from src.cp_client import ControlPlaneClient
from src.handlers import gateway_binding, gateway_instance

CRDS = Path(__file__).parents[2] / "charts" / "stoa-platform" / "crds"
KUBECONFIG = os.environ.get("STOA_TEST_KUBECONFIG")
GATEWAY = {"displayName": "G", "gatewayType": "kong", "environment": "dev", "baseUrl": "http://g"}
BINDING = {"apiRef": {"name": "petstore"}, "gatewayRef": {"name": "g"}}
SPECS = {"gatewayinstances": GATEWAY, "gatewaybindings": BINDING}
HANDLERS = {"gatewayinstances": gateway_instance, "gatewaybindings": gateway_binding}
IDS = {"cpGatewayId": "gw-1", "gatewayResourceId": "dep-1", "phase": "online"}
CASES = [
    (plural, action, health)
    for plural in HANDLERS
    for action in ("create", "update", "resume", "timer")
    for health in ("online", "maintenance", "unavailable")
]


def crd(plural: str) -> dict:
    return yaml.safe_load((CRDS / f"{plural}.gostoa.dev.yaml").read_text())


def status_schema(plural: str) -> dict:
    schema = crd(plural)["spec"]["versions"][0]["schema"]["openAPIV3Schema"]
    return schema["properties"]["status"]


def prune(value, schema: dict):
    """Drop the undeclared fields as the API server does before it stores an object."""
    if isinstance(value, list):
        return [prune(item, schema.get("items", {})) for item in value]
    if not isinstance(value, dict) or schema.get("x-kubernetes-preserve-unknown-fields"):
        return value
    declared = schema.get("properties", {})
    return {key: prune(item, declared[key]) for key, item in value.items() if key in declared}


async def written_status(plural, action, health, httpx_mock, monkeypatch) -> dict:
    """Run a real handler and return the status that it asks Kubernetes to store."""

    def control_plane(request: httpx.Request) -> httpx.Response:
        if health == "unavailable":
            return httpx.Response(503)
        if request.url.path.endswith("catalog-entries"):
            entry = {"id": "cat-1", "api_name": "petstore", "tenant_id": "tenant-a"}
            return httpx.Response(200, json=[entry])
        if request.url.path == "/v1/admin/deployments":
            return httpx.Response(201, json=[{"id": "dep-1"}])
        if request.url.path.startswith("/v1/admin/deployments/"):
            state = {"tenant_id": "tenant-a"}
            return httpx.Response(200, json={"sync_status": "synced", "desired_state": state})
        if request.method == "GET" and request.url.path == "/v1/admin/gateways":
            return httpx.Response(200, json={"items": [{"id": "gw-1", "name": "g"}]})
        return httpx.Response(200, json={"id": "gw-1", "status": health, "sync_status": "synced"})

    httpx_mock.add_callback(control_plane, is_reusable=True)
    module = HANDLERS[plural]
    monkeypatch.setattr(module, "cp_client", ControlPlaneClient("http://control-plane", ""))
    patch = kopf.Patch()
    kind = "gwi" if plural == "gatewayinstances" else "gwb"
    spec = SPECS[plural]
    try:
        await getattr(module, f"on_{kind}_{action}")(
            spec=spec,
            old={},
            new={"spec": spec},
            diff=None,
            name="g",
            namespace="default",
            status={} if action == "create" else IDS,
            patch=patch,
        )
    except kopf.TemporaryError:
        assert health == "unavailable"
    return dict(patch.status)


@pytest.mark.parametrize(("plural", "action", "health"), CASES)
async def test_regression_crd_keeps_the_written_status(
    plural, action, health, httpx_mock, monkeypatch
):
    status = await written_status(plural, action, health, httpx_mock, monkeypatch)
    schema = status_schema(plural)
    assert status
    assert prune(status, schema) == status
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(status)


def test_regression_gateway_status_declares_the_sync_fields():
    fields = status_schema("gatewayinstances")["properties"]
    bindings = status_schema("gatewaybindings")["properties"]
    assert fields["gatewayResourceId"]["type"] == "string"
    assert fields["syncStatus"]["enum"] == bindings["syncStatus"]["enum"]


def kubectl(*args: str, stdin: dict | None = None) -> str:
    run = subprocess.run(  # noqa: S603
        ["kubectl", "--kubeconfig", KUBECONFIG, *args],  # noqa: S607
        input=json.dumps(stdin) if stdin else None,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, run.stderr
    return run.stdout


@pytest.mark.skipif(not KUBECONFIG, reason="STOA_TEST_KUBECONFIG is not set")
@pytest.mark.parametrize(("plural", "action", "health"), CASES)
async def test_api_server_keeps_the_written_status(plural, action, health, httpx_mock, monkeypatch):
    status = await written_status(plural, action, health, httpx_mock, monkeypatch)
    definition = crd(plural)
    kubectl("apply", "-f", "-", stdin=definition)
    kubectl("wait", "--for=condition=Established", f"crd/{plural}.gostoa.dev", "--timeout=30s")
    name = f"{action}-{health}"
    target = (f"{plural}.gostoa.dev", name, "--namespace=default")
    resource = {
        "apiVersion": "gostoa.dev/v1alpha1",
        "kind": definition["spec"]["names"]["kind"],
        "metadata": {"name": name, "namespace": "default"},
        "spec": SPECS[plural],
    }
    kubectl("apply", "-f", "-", stdin=resource)
    try:
        change = json.dumps({"status": status})
        kubectl("patch", *target, "--subresource=status", "--type=merge", f"--patch={change}")
        assert json.loads(kubectl("get", *target, "--output=json"))["status"] == status
    finally:
        kubectl("delete", *target)
