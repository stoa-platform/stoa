# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for lifecycle state, drafts and validation (CAB-3036)."""

import json
from pathlib import Path

SNAPSHOT_PATH = Path(__file__).resolve().parents[1] / "openapi-snapshot.json"


def _ref(name: str) -> dict:
    return {"$ref": f"#/components/schemas/{name}"}


def _nullable(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


def _assert_refs_resolve(node: object, schemas: dict) -> None:
    if isinstance(node, dict):
        if "$ref" in node:
            ref = node["$ref"]
            assert ref.startswith("#/components/schemas/"), ref
            assert ref.removeprefix("#/components/schemas/") in schemas, ref
        for value in node.values():
            _assert_refs_resolve(value, schemas)
    elif isinstance(node, list):
        for item in node:
            _assert_refs_resolve(item, schemas)


def test_regression_cab_3036_lifecycle_state_drafts_validation() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    paths = snapshot["paths"]
    schemas = snapshot["components"]["schemas"]
    drafts = "/v1/tenants/{tenant_id}/apis/lifecycle/drafts"
    state = "/v1/tenants/{tenant_id}/apis/{api_id}/lifecycle"
    validate = f"{state}/validate"

    for path, method, operation_id, status, response in (
        (drafts, "post", "create_api_draft", "201", "ApiLifecycleStateResponse"),
        (state, "get", "get_api_lifecycle_state", "200", "ApiLifecycleStateResponse"),
        (validate, "post", "validate_api_draft", "200", "ApiLifecycleValidateDraftResponse"),
    ):
        assert set(paths[path]) == {method}, path
        operation = paths[path][method]
        assert operation["operationId"] == operation_id
        params = [param for param in operation["parameters"] if param["in"] == "path"]
        expected = ["tenant_id"] if path == drafts else ["api_id", "tenant_id"]
        assert sorted(param["name"] for param in params) == expected
        for param in params:
            assert param["required"] is True
            assert param["schema"]["type"] == "string"
        responses = operation["responses"]
        assert {code for code in responses if code.startswith("2")} == {status}
        assert responses[status]["content"]["application/json"]["schema"] == _ref(response)
        _assert_refs_resolve(operation, schemas)

    create_draft = paths[drafts]["post"]
    query = {param["name"]: param for param in create_draft["parameters"] if param["in"] == "query"}
    environment = query["environment"]
    assert environment["required"] is False
    assert environment["schema"]["anyOf"] == [{"type": "string"}, {"type": "null"}]

    creation = create_draft["requestBody"]
    assert creation["required"] is True
    assert creation["content"]["application/json"]["schema"] == _ref("ApiLifecycleCreateDraftRequest")
    assert "requestBody" not in paths[state]["get"]
    validation = paths[validate]["post"]["requestBody"]
    assert validation.get("required", False) is False
    body = validation["content"]["application/json"]["schema"]
    assert body["anyOf"] == [_ref("ApiLifecycleValidateDraftRequest"), {"type": "null"}]

    def check_model(name: str, required: dict, optional: dict | None = None) -> None:
        model = schemas[name]
        assert model["type"] == "object", name
        assert set(model.get("required", [])) == set(required), name
        properties = {
            field: {key: value for key, value in prop.items() if key != "title"}
            for field, prop in model["properties"].items()
        }
        assert properties == required | (optional or {}), name
        _assert_refs_resolve(model, schemas)

    string = {"type": "string"}
    uuid = {"type": "string", "format": "uuid"}
    timestamp = {"type": "string", "format": "date-time"}
    tags = {"type": "array", "items": string}
    check_model(
        "ApiLifecycleCreateDraftRequest",
        required={
            "name": {"type": "string", "minLength": 1, "maxLength": 255},
            "display_name": {"type": "string", "minLength": 1, "maxLength": 255},
            "backend_url": {"type": "string", "minLength": 1, "maxLength": 500},
        },
        optional={
            "version": {"type": "string", "minLength": 1, "maxLength": 50, "default": "1.0.0"},
            "description": {"type": "string", "default": ""},
            "openapi_spec": {"anyOf": [string, {"type": "object", "additionalProperties": True}, {"type": "null"}]},
            "spec_reference": _nullable({"type": "string", "maxLength": 500}),
            "tags": tags,
            "owner_team": _nullable({"type": "string", "maxLength": 255}),
        },
    )
    check_model(
        "ApiLifecycleValidateDraftRequest",
        required={},
        optional={"reason": _nullable({"type": "string", "maxLength": 1000})},
    )
    check_model(
        "ApiLifecycleValidateDraftResponse",
        required={
            "tenant_id": string,
            "api_id": string,
            "status": string,
            "validation": _ref("ApiLifecycleValidationResultResponse"),
            "lifecycle": _ref("ApiLifecycleStateResponse"),
        },
    )
    check_model(
        "ApiLifecycleValidationResultResponse",
        required={"valid": {"type": "boolean"}, "code": string, "message": string, "spec_source": string},
        optional={
            "spec_format": _nullable(string),
            "spec_version": _nullable(string),
            "title": _nullable(string),
            "version": _nullable(string),
            "path_count": {"type": "integer", "default": 0},
            "operation_count": {"type": "integer", "default": 0},
            "validated_at": _nullable(timestamp),
        },
    )
    check_model(
        "ApiLifecycleStateResponse",
        required={
            "catalog_id": uuid,
            "tenant_id": string,
            "api_id": string,
            "api_name": string,
            "display_name": string,
            "version": string,
            "description": string,
            "backend_url": string,
            "catalog_status": string,
            "lifecycle_phase": string,
            "portal_published": {"type": "boolean"},
            "tags": tags,
            "spec": _ref("ApiLifecycleSpecResponse"),
            "deployments": {"type": "array", "items": _ref("ApiLifecycleGatewayDeploymentResponse")},
            "promotions": {"type": "array", "items": _ref("ApiLifecyclePromotionResponse")},
            "portal": _ref("ApiLifecyclePortalResponse"),
        },
        optional={"last_error": _nullable(string)},
    )
    check_model(
        "ApiLifecycleSpecResponse",
        required={"source": string, "has_openapi_spec": {"type": "boolean"}},
        optional={
            "git_path": _nullable(string),
            "git_commit_sha": _nullable(string),
            "reference": _nullable(string),
            "fallback_reason": _nullable(string),
        },
    )
    check_model(
        "ApiLifecycleGatewayDeploymentResponse",
        required={
            "id": uuid,
            "environment": string,
            "gateway_instance_id": uuid,
            "gateway_name": string,
            "gateway_type": string,
            "sync_status": string,
            "desired_generation": {"type": "integer"},
            "synced_generation": {"type": "integer"},
        },
        optional={
            "gateway_resource_id": _nullable(string),
            "public_url": _nullable(string),
            "sync_error": _nullable(string),
            "last_sync_attempt": _nullable(timestamp),
            "last_sync_success": _nullable(timestamp),
            "policy_sync_status": _nullable(string),
            "policy_sync_error": _nullable(string),
            "sync_steps": {"type": "array", "items": _ref("ApiLifecycleSyncStepResponse")},
        },
    )
    check_model(
        "ApiLifecycleSyncStepResponse",
        required={"name": string, "status": string},
        optional={"detail": _nullable(string), "started_at": _nullable(string), "completed_at": _nullable(string)},
    )
    check_model(
        "ApiLifecyclePromotionResponse",
        required={
            "id": uuid,
            "source_environment": string,
            "target_environment": string,
            "status": string,
            "message": string,
            "requested_by": string,
        },
        optional={
            "approved_by": _nullable(string),
            "completed_at": _nullable(timestamp),
            "source_deployment_id": _nullable(uuid),
            "target_deployment_id": _nullable(uuid),
            "target_gateway_ids": {"type": "array", "items": uuid},
        },
    )
    check_model(
        "ApiLifecyclePortalResponse",
        required={"published": {"type": "boolean"}, "status": string},
        optional={
            "publications": {"type": "array", "items": _ref("ApiLifecyclePortalPublicationResponse")},
            "last_result": _nullable(string),
            "last_environment": _nullable(string),
            "last_gateway_instance_id": _nullable(uuid),
            "last_deployment_id": _nullable(uuid),
            "last_published_at": _nullable(timestamp),
        },
    )
    check_model(
        "ApiLifecyclePortalPublicationResponse",
        required={
            "environment": string,
            "gateway_instance_id": uuid,
            "deployment_id": uuid,
            "publication_status": string,
            "result": string,
            "spec_hash": string,
            "published_at": timestamp,
        },
    )
