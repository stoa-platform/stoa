# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Verify the lifecycle delivery contract directly from the snapshot (CAB-3037)."""

import json
from pathlib import Path

SNAPSHOT_PATH = Path(__file__).resolve().parents[1] / "openapi-snapshot.json"


def _ref(name: str) -> dict[str, str]:
    return {"$ref": f"#/components/schemas/{name}"}


def _assert_local_refs_resolve(node: object, snapshot: dict, visited: set[str]) -> None:
    if isinstance(node, dict):
        if "$ref" in node:
            ref = node["$ref"]
            assert ref.startswith("#/"), ref
            if ref not in visited:
                visited.add(ref)
                target = snapshot
                for part in ref[2:].split("/"):
                    key = part.replace("~1", "/").replace("~0", "~")
                    target = target[int(key)] if isinstance(target, list) else target[key]
                _assert_local_refs_resolve(target, snapshot, visited)
        for value in node.values():
            _assert_local_refs_resolve(value, snapshot, visited)
    elif isinstance(node, list):
        for item in node:
            _assert_local_refs_resolve(item, snapshot, visited)


def test_regression_cab_3037_lifecycle_delivery() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    schemas = snapshot["components"]["schemas"]
    prefix = "/v1/tenants/{tenant_id}/apis/{api_id}/lifecycle"
    visited: set[str] = set()

    for action, operation_id, request, response in (
        (
            "deployments",
            "deploy_api_to_lifecycle_gateway",
            "ApiLifecycleDeployRequest",
            "ApiLifecycleDeployResponse",
        ),
        (
            "promotions",
            "promote_api_through_lifecycle",
            "ApiLifecyclePromoteRequest",
            "ApiLifecyclePromotionRequestResponse",
        ),
        (
            "publications",
            "publish_api_to_lifecycle_portal",
            "ApiLifecyclePublishRequest",
            "ApiLifecyclePublishResponse",
        ),
    ):
        path = f"{prefix}/{action}"
        entry = snapshot["paths"][path]
        assert set(entry) == {"post"}, path
        operation = entry["post"]
        assert operation["operationId"] == operation_id, path
        params = operation["parameters"]
        assert sorted(param["name"] for param in params) == ["api_id", "tenant_id"], path
        for param in params:
            assert param["in"] == "path"
            assert param["required"] is True
            assert param["schema"]["type"] == "string"

        body = operation["requestBody"]
        assert body["required"] is True
        assert body["content"]["application/json"]["schema"] == _ref(request), path
        responses = operation["responses"]
        assert set(responses) == {"200", "422"}, path
        assert responses["200"]["content"]["application/json"]["schema"] == _ref(response), path
        assert responses["422"] == {
            "description": "Validation Error",
            "content": {"application/json": {"schema": _ref("HTTPValidationError")}},
        }, path
        _assert_local_refs_resolve(operation, snapshot, visited)

    # Following the response references must reach the entire existing lifecycle state.
    for name in (
        "ApiLifecycleStateResponse",
        "ApiLifecycleSpecResponse",
        "ApiLifecycleGatewayDeploymentResponse",
        "ApiLifecycleSyncStepResponse",
        "ApiLifecyclePromotionResponse",
        "ApiLifecyclePortalResponse",
        "ApiLifecyclePortalPublicationResponse",
    ):
        assert f"#/components/schemas/{name}" in visited, name

    def check_model(name: str, required: dict, optional: dict | None = None) -> None:
        model = schemas[name]
        assert model["type"] == "object", name
        assert set(model["required"]) == set(required), name
        properties = {
            field: {key: value for key, value in prop.items() if key != "title"}
            for field, prop in model["properties"].items()
        }
        assert properties == required | (optional or {}), name

    string = {"type": "string"}
    uuid = {"type": "string", "format": "uuid"}
    environment = {"type": "string", "minLength": 1, "maxLength": 50}
    gateway = {"anyOf": [uuid, {"type": "null"}]}
    force = {"type": "boolean", "default": False}
    for name in ("ApiLifecycleDeployRequest", "ApiLifecyclePublishRequest"):
        check_model(
            name,
            required={"environment": environment},
            optional={"gateway_instance_id": gateway, "force": force},
        )
    check_model(
        "ApiLifecyclePromoteRequest",
        required={"source_environment": environment, "target_environment": environment},
        optional={"source_gateway_instance_id": gateway, "target_gateway_instance_id": gateway, "force": force},
    )

    common = {"tenant_id": string, "api_id": string, "lifecycle": _ref("ApiLifecycleStateResponse")}
    deployment = {**common, "environment": string, "gateway_instance_id": uuid, "deployment_id": uuid}
    check_model("ApiLifecycleDeployResponse", required={**deployment, "deployment_status": string, "action": string})
    check_model(
        "ApiLifecyclePromotionRequestResponse",
        required={
            **common,
            "promotion_id": uuid,
            "source_environment": string,
            "target_environment": string,
            "source_gateway_instance_id": uuid,
            "target_gateway_instance_id": uuid,
            "target_deployment_id": uuid,
            "promotion_status": string,
            "deployment_status": string,
            "result": string,
        },
    )
    check_model(
        "ApiLifecyclePublishResponse",
        required={
            **deployment,
            "publication_status": string,
            "portal_published": {"type": "boolean"},
            "result": string,
        },
    )
