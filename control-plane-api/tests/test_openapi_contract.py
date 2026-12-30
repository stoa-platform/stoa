"""Check the public API. Regenerate from control-plane-api with python -I generate_openapi.py."""

import json
import subprocess
import sys
import tempfile
from functools import cache
from pathlib import Path

import pytest

from src.config import Settings

SNAPSHOT_PATH = Path(__file__).parent.parent / "openapi-snapshot.json"

REQUIRED_PATHS = [
    "/v1/tenants",
    "/v1/subscriptions",
    "/v1/admin/gateways",
    "/v1/mcp/servers",
    "/health",
    # CAB-1671: expanded contract coverage for 10 critical routers
    "/v1/consumers",
    "/v1/tenants/{tenant_id}/contracts",
    "/v1/portal",
    "/v1/platform",
]

# CAB-1671: Core response schemas that MUST exist in the OpenAPI spec.
# Any removal is a breaking change.
REQUIRED_SCHEMAS = [
    "TenantResponse",
    "SubscriptionResponse",
    "ContractResponse",
    "GatewayInstanceResponse",
    "MCPServerResponse",
    "PlatformStatusResponse",
    # Phase 1 additions
    "APIResponse",
    "ConsumerResponse",
    "DeploymentResponse",
    "ConsumerListResponse",
    "DeploymentListResponse",
]

# CAB-1671: Required fields per schema — catches silent field removals.
REQUIRED_FIELDS = {
    "TenantResponse": ["id", "name", "status"],
    "SubscriptionResponse": ["id", "status", "api_id"],
    "ContractResponse": ["id", "name", "status", "tenant_id"],
    "GatewayInstanceResponse": ["id", "name", "gateway_type", "status"],
    "PlatformStatusResponse": ["gitops", "timestamp"],
    "APIResponse": ["id", "name", "tenant_id"],
    "ConsumerResponse": ["id", "name", "tenant_id", "status"],
    "DeploymentResponse": ["id", "tenant_id", "status"],
}


@cache
def _public_contract() -> dict:
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / "openapi.json"
        subprocess.run(  # noqa: S603 - fixed local Python command
            [sys.executable, "-I", "generate_openapi.py", "--output", str(output)],
            cwd=SNAPSHOT_PATH.parent,
            check=True,
        )
        return json.loads(output.read_text(encoding="utf-8"))


class TestOpenAPIContract:
    def _get_live_schema(self) -> dict:
        return _public_contract()

    def test_regression_cab_3362_public_contract(self):
        """Catch drift inside operations, validation constraints and security too."""
        assert self._get_live_schema() == json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))

    def test_openapi_paths_match_snapshot(self):
        """API paths must match committed snapshot (catches added/removed endpoints)."""
        assert SNAPSHOT_PATH.exists(), (
            f"OpenAPI snapshot not found at {SNAPSHOT_PATH}. "
            "Run the snapshot generation command in the module docstring."
        )

        with open(SNAPSHOT_PATH) as f:
            snapshot = json.load(f)

        live = self._get_live_schema()

        snapshot_paths = set(snapshot.get("paths", {}).keys())
        live_paths = set(live.get("paths", {}).keys())

        added = live_paths - snapshot_paths
        removed = snapshot_paths - live_paths

        assert not added and not removed, (
            f"API paths changed. Update the snapshot.\n  Added: {sorted(added)}\n  Removed: {sorted(removed)}"
        )

    def test_openapi_schemas_match_snapshot(self):
        """Schema names must match committed snapshot (catches added/removed models)."""
        with open(SNAPSHOT_PATH) as f:
            snapshot = json.load(f)

        live = self._get_live_schema()

        snapshot_schemas = set(snapshot.get("components", {}).get("schemas", {}).keys())
        live_schemas = set(live.get("components", {}).get("schemas", {}).keys())

        added = live_schemas - snapshot_schemas
        removed = snapshot_schemas - live_schemas

        assert not added and not removed, (
            f"Schema names changed. Update the snapshot.\n  Added: {sorted(added)}\n  Removed: {sorted(removed)}"
        )

    def test_regression_cab_2766_tenant_api_operations_in_snapshot(self) -> None:
        snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        live = self._get_live_schema()
        path = "/v1/tenants/{tenant_id}/apis/{api_id}/openapi"
        schema = "APIOpenAPISpecResponse"

        assert snapshot["paths"][path]["get"] == live["paths"][path]["get"]
        assert snapshot["components"]["schemas"][schema] == live["components"]["schemas"][schema]

    def test_regression_cab_2766_portal_plans_in_snapshot(self) -> None:
        """CAB-3032: keep the portal plans GET and its response model in sync with FastAPI."""
        snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        live = self._get_live_schema()
        path = "/v1/portal/plans/{tenant_id}"
        schema = "PlanListResponse"

        assert snapshot["paths"][path]["get"] == live["paths"][path]["get"]
        assert snapshot["components"]["schemas"][schema] == live["components"]["schemas"][schema]

    def test_regression_cab_2766_audit_reports_in_snapshot(self) -> None:
        """Keep the audit reporting operations and response schemas in sync with FastAPI (CAB-3034)."""
        snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        live = self._get_live_schema()

        for path in ("/v1/audit/{tenant_id}/stats", "/v1/audit/{tenant_id}/actions"):
            assert snapshot["paths"][path]["get"] == live["paths"][path]["get"]

        for schema in ("AuditActionCount", "AuditActionsResponse", "AuditStatsResponse"):
            assert snapshot["components"]["schemas"][schema] == live["components"]["schemas"][schema]

    def test_regression_cab_2766_lifecycle_state_drafts_validation_in_snapshot(self) -> None:
        """Verify the CAB-3036 lifecycle operations as part of the CAB-2766 snapshot checks."""
        snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        live = self._get_live_schema()

        for path, method in (
            ("/v1/tenants/{tenant_id}/apis/lifecycle/drafts", "post"),
            ("/v1/tenants/{tenant_id}/apis/{api_id}/lifecycle", "get"),
            ("/v1/tenants/{tenant_id}/apis/{api_id}/lifecycle/validate", "post"),
        ):
            assert set(snapshot["paths"][path]) == {method}, path
            assert set(live["paths"][path]) == {method}, path
            assert snapshot["paths"][path][method] == live["paths"][path][method], path

        for name in (
            "ApiLifecycleCreateDraftRequest",
            "ApiLifecycleGatewayDeploymentResponse",
            "ApiLifecyclePortalPublicationResponse",
            "ApiLifecyclePortalResponse",
            "ApiLifecyclePromotionResponse",
            "ApiLifecycleSpecResponse",
            "ApiLifecycleStateResponse",
            "ApiLifecycleSyncStepResponse",
            "ApiLifecycleValidateDraftRequest",
            "ApiLifecycleValidateDraftResponse",
            "ApiLifecycleValidationResultResponse",
        ):
            assert snapshot["components"]["schemas"][name] == live["components"]["schemas"][name], name

    def test_regression_cab_2766_lifecycle_delivery_in_snapshot(self) -> None:
        """Compare lifecycle delivery operations and models with FastAPI (CAB-3037)."""
        snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        live = self._get_live_schema()
        prefix = "/v1/tenants/{tenant_id}/apis/{api_id}/lifecycle"

        for action in ("deployments", "promotions", "publications"):
            path = f"{prefix}/{action}"
            assert set(snapshot["paths"][path]) == {"post"}, path
            assert set(live["paths"][path]) == {"post"}, path
            assert snapshot["paths"][path]["post"] == live["paths"][path]["post"], path

        for name in (
            "ApiLifecycleDeployRequest",
            "ApiLifecycleDeployResponse",
            "ApiLifecyclePromoteRequest",
            "ApiLifecyclePromotionRequestResponse",
            "ApiLifecyclePublishRequest",
            "ApiLifecyclePublishResponse",
        ):
            assert snapshot["components"]["schemas"][name] == live["components"]["schemas"][name], name

    def test_regression_cab_2766_internal_audit_excluded_from_public_contract(self) -> None:
        """Keep internal audit emission and its request model out of the public snapshot."""
        snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        assert isinstance(snapshot, dict)
        assert "/v1/internal/audit/emit" not in self._get_live_schema()["paths"]
        paths = snapshot["paths"]
        components = snapshot["components"]
        assert isinstance(paths, dict)
        assert isinstance(components, dict)
        schemas = components["schemas"]
        assert isinstance(schemas, dict)

        assert "/v1/internal/audit/emit" not in paths, "The public snapshot includes /v1/internal/audit/emit"
        assert "AuditEmitRequest" not in schemas, "The public snapshot includes AuditEmitRequest"

    def test_regression_cab_2766_tool_permissions_artifact_in_snapshot(self) -> None:
        snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        live = self._get_live_schema()
        path = "/v1/tenants/{tenant_id}/tool-permissions/artifact"

        assert snapshot["paths"][path]["get"] == live["paths"][path]["get"]

    def test_regression_cab_2766_gateway_guardrails_and_overview_in_snapshot(self) -> None:
        snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        live = self._get_live_schema()

        for path in ("/v1/admin/gateways/guardrails/config", "/v1/admin/gateways/{gateway_id}/overview"):
            assert set(snapshot["paths"][path]) == {"get"}
            assert snapshot["paths"][path]["get"] == live["paths"][path]["get"], path

        for name in (
            "GuardrailsConfigResponse",
            "GatewayOverviewApi",
            "GatewayOverviewApiSource",
            "GatewayOverviewDataQuality",
            "GatewayOverviewDataQualitySeverity",
            "GatewayOverviewGateway",
            "GatewayOverviewMetricsStatus",
            "GatewayOverviewPolicy",
            "GatewayOverviewPolicyBindingSource",
            "GatewayOverviewPolicyTarget",
            "GatewayOverviewResolvedConfig",
            "GatewayOverviewResponse",
            "GatewayOverviewRoutePreview",
            "GatewayOverviewRuntime",
            "GatewayOverviewRuntimeFreshness",
            "GatewayOverviewRuntimeStatus",
            "GatewayOverviewSource",
            "GatewayOverviewSummary",
            "GatewayOverviewSync",
            "GatewayOverviewSyncStatus",
            "GatewayOverviewVisibility",
            "GatewayOverviewWarning",
        ):
            assert snapshot["components"]["schemas"][name] == live["components"]["schemas"][name], name

    # Pydantic internal schemas that vary across versions (e.g. 2.5 vs 2.12)
    PYDANTIC_INTERNAL_SCHEMAS = {"ValidationError", "HTTPValidationError"}

    def test_openapi_schema_properties_match_snapshot(self):
        """Schema property names must match snapshot (catches added/removed fields)."""
        with open(SNAPSHOT_PATH) as f:
            snapshot = json.load(f)

        live = self._get_live_schema()

        snapshot_schemas = snapshot.get("components", {}).get("schemas", {})
        live_schemas = live.get("components", {}).get("schemas", {})

        diffs = []
        for name in sorted(set(snapshot_schemas) & set(live_schemas)):
            if name in self.PYDANTIC_INTERNAL_SCHEMAS:
                continue
            snap_props = set(snapshot_schemas[name].get("properties", {}).keys())
            live_props = set(live_schemas[name].get("properties", {}).keys())
            added = live_props - snap_props
            removed = snap_props - live_props
            if added or removed:
                diffs.append(f"  {name}: +{sorted(added)} -{sorted(removed)}")

        assert not diffs, "Schema properties changed. Update the snapshot.\n" + "\n".join(diffs)

    def test_openapi_schema_has_required_paths(self):
        """Key API endpoints must be present in the schema."""
        live = self._get_live_schema()
        paths = live.get("paths", {})

        for path in REQUIRED_PATHS:
            matching = [p for p in paths if p.startswith(path)]
            assert matching, f"Required path prefix '{path}' not found in OpenAPI schema"

    def test_openapi_schema_version(self):
        """The offline contract uses the default application version."""
        live = self._get_live_schema()
        assert live["info"]["version"] == Settings.model_fields["VERSION"].get_default(call_default_factory=True)

    def test_openapi_schema_has_core_schemas(self):
        """Core response schemas must exist (CAB-1671: expanded list)."""
        live = self._get_live_schema()
        schemas = live.get("components", {}).get("schemas", {})

        for schema_name in REQUIRED_SCHEMAS:
            assert schema_name in schemas, f"Core schema '{schema_name}' not found in OpenAPI"

    def test_openapi_schema_required_fields(self):
        """Required fields per schema must exist — catches silent field removals (CAB-1671)."""
        live = self._get_live_schema()
        schemas = live.get("components", {}).get("schemas", {})

        for schema_name, required_fields in REQUIRED_FIELDS.items():
            assert schema_name in schemas, f"Schema '{schema_name}' not found"
            props = set(schemas[schema_name].get("properties", {}).keys())
            for field in required_fields:
                assert field in props, (
                    f"Required field '{field}' missing from schema '{schema_name}'. Available: {sorted(props)[:15]}"
                )

    def test_openapi_schema_field_types_stable(self):
        """Field types must not change silently — catches type regressions (CAB-1671)."""
        with open(SNAPSHOT_PATH) as f:
            snapshot = json.load(f)

        live = self._get_live_schema()

        snapshot_schemas = snapshot.get("components", {}).get("schemas", {})
        live_schemas = live.get("components", {}).get("schemas", {})

        type_diffs = []
        for name in sorted(set(snapshot_schemas) & set(live_schemas)):
            if name in self.PYDANTIC_INTERNAL_SCHEMAS:
                continue
            snap_props = snapshot_schemas[name].get("properties", {})
            live_props = live_schemas[name].get("properties", {})
            for prop_name in sorted(set(snap_props) & set(live_props)):
                snap_type = snap_props[prop_name].get("type")
                live_type = live_props[prop_name].get("type")
                if snap_type and live_type and snap_type != live_type:
                    type_diffs.append(f"  {name}.{prop_name}: {snap_type} -> {live_type}")

        assert not type_diffs, "Schema field types changed. Update the snapshot.\n" + "\n".join(type_diffs)

    def test_openapi_methods_stable(self):
        """HTTP methods per path must not change silently (CAB-1671)."""
        with open(SNAPSHOT_PATH) as f:
            snapshot = json.load(f)

        live = self._get_live_schema()

        snapshot_paths = snapshot.get("paths", {})
        live_paths = live.get("paths", {})

        method_diffs = []
        for path in sorted(set(snapshot_paths) & set(live_paths)):
            snap_methods = set(snapshot_paths[path].keys())
            live_methods = set(live_paths[path].keys())
            added = live_methods - snap_methods
            removed = snap_methods - live_methods
            if added or removed:
                method_diffs.append(f"  {path}: +{sorted(added)} -{sorted(removed)}")

        assert not method_diffs, "HTTP methods changed on existing paths. Update the snapshot.\n" + "\n".join(
            method_diffs
        )


class TestCAB2159BackendGaps:
    """Regression guards for CAB-2159 — OpenAPI contract gaps blocking UI-1-Wave2.

    See ``control-plane-ui/rewrite-bugs.md`` for the original discovery notes.
    """

    def _get_schemas(self) -> dict:
        return _public_contract().get("components", {}).get("schemas", {})

    # ---------------------------------------------------------------------
    # BUG-1 — ApplicationResponse must be the canonical schema name
    # ---------------------------------------------------------------------

    def test_bug1_application_response_is_canonical(self):
        """Portal ``ApplicationResponse`` must collapse to an un-namespaced schema.

        Namespaced ``src__routers__portal_applications__ApplicationResponse`` forces
        the UI to spell the namespace in consumer code. Admin variant is renamed
        to ``AdminApplicationResponse`` so only one class owns the short name.
        """
        schemas = self._get_schemas()
        assert "ApplicationResponse" in schemas, (
            "ApplicationResponse missing — portal class must own the canonical name"
        )
        assert "AdminApplicationResponse" in schemas, (
            "AdminApplicationResponse missing — admin router class must be renamed "
            "to free the canonical name for portal"
        )
        # Namespaced aliases must NOT leak — they are the symptom of the collision
        namespaced = [k for k in schemas if k.startswith("src__routers__") and "ApplicationResponse" in k]
        assert not namespaced, (
            f"Namespaced ApplicationResponse variants still present: {namespaced}. Both class names must be distinct."
        )

    # ---------------------------------------------------------------------
    # BUG-2 — GatewayInstanceResponse must expose ``source`` + Literal enums
    # ---------------------------------------------------------------------

    def test_bug2_gateway_instance_response_source_field(self):
        """``source`` column exists on the ORM model — must be in the response schema."""
        gir = self._get_schemas().get("GatewayInstanceResponse", {})
        props = gir.get("properties", {})
        assert "source" in props, (
            "GatewayInstanceResponse.source missing — ORM has it (CAB-1979), "
            "response schema must expose it so UI can branch on argocd vs self_register"
        )

    def test_bug2_gateway_instance_response_enum_fields(self):
        """``gateway_type``, ``mode``, ``status`` must be ``enum`` not plain string."""
        gir = self._get_schemas().get("GatewayInstanceResponse", {})
        props = gir.get("properties", {})

        def _has_enum(prop: dict) -> bool:
            if "enum" in prop:
                return True
            return any("enum" in sub for sub in prop.get("anyOf", []))

        for field in ("gateway_type", "mode", "status", "source"):
            assert _has_enum(props.get(field, {})), (
                f"GatewayInstanceResponse.{field} must be Literal[...] not plain str. Current: {props.get(field)}"
            )

    # ---------------------------------------------------------------------
    # BUG-4 — APIResponse must expose ``created_at``/``updated_at``/``audience``
    # ---------------------------------------------------------------------

    def test_bug4_api_response_timestamps_and_audience(self):
        """APIResponse must carry the same timestamp + audience contract as siblings."""
        ar = self._get_schemas().get("APIResponse", {})
        props = ar.get("properties", {})
        for field in ("created_at", "updated_at", "audience"):
            assert field in props, (
                f"APIResponse.{field} missing — UI consumes all three (see control-plane-ui/rewrite-bugs.md BUG-4)"
            )

    def test_bug4_api_response_audience_is_enum(self):
        """``audience`` must narrow to ``public|internal|partner``."""
        ar = self._get_schemas().get("APIResponse", {})
        audience = ar.get("properties", {}).get("audience", {})
        values = set(audience.get("enum") or [])
        if not values:
            for sub in audience.get("anyOf", []):
                values |= set(sub.get("enum") or [])
        assert values == {
            "public",
            "internal",
            "partner",
        }, f"APIResponse.audience must be Literal['public','internal','partner']. Got: {values}"


@pytest.mark.parametrize("change", ["add", "remove", "rename"])
def test_regression_cab_3362_drift_diagnostics(change, monkeypatch):
    contract = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    checks = TestOpenAPIContract()
    monkeypatch.setattr(checks, "_get_live_schema", lambda: contract)
    check = checks.test_openapi_paths_match_snapshot
    if change == "add":
        contract["paths"]["/unexpected"] = {}
        message = "Added: .*unexpected"
    elif change == "remove":
        del contract["paths"]["/v1/docs/search"]
        message = "Removed: .*docs/search"
    else:
        schemas = contract["components"]["schemas"]
        schemas["Renamed"] = schemas.pop("TenantResponse")
        check = checks.test_openapi_schemas_match_snapshot
        message = r"Added: .*Renamed.*\n.*Removed: .*TenantResponse"
    with pytest.raises(AssertionError, match=message):
        check()
