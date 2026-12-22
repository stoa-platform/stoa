# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for gateway guardrails and overview in the OpenAPI snapshot (CAB-3035)."""

import json
from pathlib import Path

SNAPSHOT_PATH = Path(__file__).resolve().parents[1] / "openapi-snapshot.json"


def test_regression_cab_3035_gateway_guardrails_overview() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    paths = snapshot["paths"]
    schemas = snapshot["components"]["schemas"]
    config_path = "/v1/admin/gateways/guardrails/config"
    overview_path = "/v1/admin/gateways/{gateway_id}/overview"
    for path, operation_id, response_model in (
        (config_path, "get_guardrails_config", "GuardrailsConfigResponse"),
        (overview_path, "get_gateway_overview", "GatewayOverviewResponse"),
    ):
        assert set(paths[path]) == {"get"}
        operation = paths[path]["get"]
        assert operation["operationId"] == operation_id
        response = operation["responses"]["200"]["content"]["application/json"]
        assert response["schema"]["$ref"] == f"#/components/schemas/{response_model}"

    gateway_id = next(p for p in paths[overview_path]["get"]["parameters"] if p["name"] == "gateway_id")
    assert gateway_id["in"] == "path"
    assert gateway_id["required"] is True
    assert gateway_id["schema"]["type"] == "string"
    assert gateway_id["schema"]["format"] == "uuid"

    flags = {
        "pii_enabled",
        "injection_detection_enabled",
        "prompt_guard_enabled",
        "content_filter_enabled",
        "rate_limit_enabled",
        "opa_policy_enabled",
    }
    config = schemas["GuardrailsConfigResponse"]
    assert set(config["required"]) == flags | {"source", "updated_at"}
    for flag in flags:
        assert config["properties"][flag]["type"] == "boolean"
    assert config["properties"]["source"]["enum"] == ["env", "runtime", "config-service"]
    assert config["properties"]["updated_at"]["format"] == "date-time"

    def fields(model: str, required: set[str], optional: set[str] | None = None) -> dict:
        schema = schemas[f"GatewayOverview{model}"]
        assert set(schema.get("required", [])) == required, model
        assert set(schema["properties"]) == required | (optional or set()), model
        return schema["properties"]

    def ref(model: str) -> str:
        return f"#/components/schemas/GatewayOverview{model}"

    sections = {
        "gateway": "Gateway",
        "visibility": "Visibility",
        "source": "Source",
        "summary": "Summary",
        "resolved_config": "ResolvedConfig",
        "sync": "Sync",
        "runtime": "Runtime",
        "data_quality": "DataQuality",
    }
    overview = fields("Response", {"generated_at", *sections}, {"schema_version"})
    assert overview["schema_version"]["default"] == "1.0"
    assert overview["generated_at"]["format"] == "date-time"
    for field, model in sections.items():
        assert overview[field]["$ref"] == ref(model)

    gateway = fields(
        "Gateway",
        {"id", "name", "display_name", "gateway_type", "environment", "status"},
        {"mode", "version", "target_gateway_type"},
    )
    assert gateway["id"]["format"] == "uuid"
    fields("Visibility", {"rbac_scope", "filtered"}, {"tenant_id"})
    fields("Source", set(), {"control_plane_revision", "last_loaded_at"})
    summary = fields(
        "Summary",
        {
            "sync_status",
            "runtime_status",
            "metrics_status",
            "apis_count",
            "expected_routes_count",
            "effective_policies_count",
            "failed_policies_count",
        },
        {"reported_routes_count", "reported_policies_count"},
    )
    assert summary["sync_status"]["$ref"] == ref("SyncStatus")
    assert summary["runtime_status"]["$ref"] == ref("RuntimeStatus")
    assert summary["metrics_status"]["$ref"] == ref("MetricsStatus")

    resolved = fields("ResolvedConfig", set(), {"apis", "policies"})
    api = fields(
        "Api",
        {
            "tenant_id",
            "api_id",
            "api_catalog_id",
            "name",
            "version",
            "source",
            "routes_count",
            "policies_count",
            "sync_status",
        },
        {"routes_preview", "backend", "last_sync_at", "last_error"},
    )
    assert api["api_catalog_id"]["format"] == "uuid"
    assert api["source"]["$ref"] == ref("ApiSource")
    assert api["sync_status"]["$ref"] == ref("SyncStatus")
    fields("ApiSource", set(), {"git_path", "git_commit_sha", "spec_hash"})
    fields("RoutePreview", {"method", "path"}, {"backend"})
    policy = fields(
        "Policy",
        {"id", "name", "type", "scope", "target", "enabled", "priority", "summary", "sync_status", "source_binding"},
    )
    assert policy["target"]["$ref"] == ref("PolicyTarget")
    assert policy["source_binding"]["$ref"] == ref("PolicyBindingSource")
    assert policy["sync_status"]["$ref"] == ref("SyncStatus")
    fields("PolicyTarget", {"type"}, {"id", "name"})
    fields("PolicyBindingSource", {"id", "scope"}, {"target_id"})

    sync = fields(
        "Sync",
        {"status", "drift"},
        {
            "desired_generation",
            "applied_generation",
            "last_reconciled_at",
            "last_error",
            "steps",
            "xds_sync",
            "policy_inventory",
        },
    )
    assert sync["status"]["$ref"] == ref("SyncStatus")
    assert sync["steps"]["type"] == "array"
    assert sync["steps"]["items"]["type"] == "object"
    runtime = fields(
        "Runtime",
        {"status"},
        {
            "last_heartbeat_at",
            "heartbeat_age_seconds",
            "version",
            "mode",
            "uptime_seconds",
            "reported_routes_count",
            "reported_policies_count",
            "mcp_tools_count",
            "requests_total",
            "error_rate",
            "memory_usage_bytes",
        },
    )
    assert runtime["status"]["$ref"] == ref("RuntimeStatus")
    quality = fields(
        "DataQuality",
        {"runtime_freshness", "heartbeat_stale_after_seconds", "metrics_status"},
        {"metrics_window_seconds", "warnings"},
    )
    assert quality["runtime_freshness"]["$ref"] == ref("RuntimeFreshness")
    assert quality["metrics_status"]["$ref"] == ref("MetricsStatus")
    warning = fields("Warning", {"code", "severity", "message"})
    assert warning["severity"]["$ref"] == ref("DataQualitySeverity")
    for array, model in (
        (resolved["apis"], "Api"),
        (resolved["policies"], "Policy"),
        (api["routes_preview"], "RoutePreview"),
        (quality["warnings"], "Warning"),
    ):
        assert array["type"] == "array"
        assert array["items"]["$ref"] == ref(model)

    assert schemas["GatewayOverviewDataQualitySeverity"]["enum"] == ["info", "warning", "error"]
    assert schemas["GatewayOverviewMetricsStatus"]["enum"] == ["available", "partial", "unavailable"]
    assert schemas["GatewayOverviewRuntimeFreshness"]["enum"] == ["fresh", "stale", "missing"]
    assert schemas["GatewayOverviewRuntimeStatus"]["enum"] == ["healthy", "degraded", "stale", "offline", "unknown"]
    assert schemas["GatewayOverviewSyncStatus"]["enum"] == ["in_sync", "pending", "drift", "failed", "unknown"]
