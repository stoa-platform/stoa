"""Pydantic schemas for gateway instance and deployment endpoints."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Literal, get_args
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from src.config import is_valid_http_url
from src.schemas.http_url import optional_http_url, required_http_url
from src.services.gateway_topology import build_endpoints, endpoint_value, normalize_gateway_topology

logger = logging.getLogger(__name__)

# CAB-2159 BUG-2 — narrowed enums so the UI can branch on exact values rather
# than carrying wire/UI adapter casts. Keep synchronized with:
#   - src/models/gateway_instance.py:GatewayType (regression: test_gateway_type_literal_matches_orm)
#   - src/models/gateway_instance.py:GatewayInstanceStatus
#   - src/models/gateway_instance.py:source column
#   - ADR-024 (Gateway 4-mode split)
GatewayTypeLiteral = Literal[
    "webmethods",
    "kong",
    "apigee",
    "aws_apigateway",
    "azure_apim",
    "gravitee",
    "stoa",
    "stoa_edge_mcp",
    "stoa_sidecar",
    "stoa_proxy",
    "stoa_shadow",
]
GatewayModeLiteral = Literal["edge-mcp", "sidecar", "proxy", "shadow", "connect"]
GatewayDeploymentModeLiteral = Literal["edge", "connect", "sidecar"]
GatewayTargetGatewayTypeLiteral = Literal[
    "stoa",
    "kong",
    "webmethods",
    "gravitee",
    "agentgateway",
    "envoy",
    "apigee",
    "aws_apigateway",
    "azure_apim",
]
GatewayTopologyLiteral = Literal["native-edge", "remote-agent", "same-pod"]
GatewayStatusLiteral = Literal["online", "offline", "degraded", "maintenance"]
GatewaySourceLiteral = Literal["argocd", "self_register", "manual"]

# =========================================================================
# Gateway Instance Schemas
# =========================================================================


def envoy_error(reason: str | None) -> str | None:
    """Publish a bounded diagnostic without echoing arbitrary agent/config text."""
    if not reason:
        return None
    for category in (
        "invalid cluster",
        "invalid route",
        "invalid listener",
        "invalid backend",
        "timeout",
        "connection refused",
        "deadline exceeded",
        "invalid policy",
        "invalid configuration",
    ):
        if category in reason.lower():
            return category
    return "Envoy synchronization failed"


def envoy_steps(steps: list[dict]) -> list[dict]:
    """Keep the trace structure, never arbitrary nested agent diagnostics."""
    safe = []
    for step in steps:
        item = {
            "name": step["name"]
            if step.get("name") in ("event_emitted", "agent_received", "adapter_connected", "api_synced")
            else "agent_step",
            "status": step["status"]
            if step.get("status") in ("running", "success", "failed", "skipped")
            else "unknown",
        }
        for key in ("started_at", "completed_at"):
            if isinstance(step.get(key), str):
                try:
                    item[key] = datetime.fromisoformat(step[key]).isoformat()
                except ValueError:
                    continue
        if step.get("detail"):
            item["detail"] = envoy_error(str(step["detail"])) if item["status"] == "failed" else None
        safe.append(item)
    return safe


# Allow modest agent clock drift without letting a future event block later ACKs/NACKs.
XDS_CLOCK_SKEW_TOLERANCE = timedelta(minutes=5)


class XdsSync(BaseModel):
    status: Literal["unknown", "pending", "acked", "nacked"] = "unknown"
    current_version: str | None = None
    last_ack_at: AwareDatetime | None = None
    last_nack_at: AwareDatetime | None = None
    last_nack_version: str | None = None
    last_nack_reason: str | None = None

    @property
    def latest_event_is_nack(self) -> bool:
        """A new request sets status to pending without superseding the last event."""
        return self.last_nack_at is not None and (self.last_ack_at is None or self.last_nack_at > self.last_ack_at)

    @field_validator("last_ack_at", "last_nack_at", mode="before")
    @classmethod
    def require_date(cls, value: object) -> object:
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        if value is not None and not isinstance(value, datetime):
            raise ValueError("Expected a timestamp")
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value

    @field_validator("last_ack_at", "last_nack_at")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value > datetime.now(UTC) + XDS_CLOCK_SKEW_TOLERANCE:
            raise ValueError("xDS timestamp exceeds the allowed clock skew")
        return value.astimezone(UTC)

    @field_validator("last_nack_reason")
    @classmethod
    def filter_reason(cls, value: str | None) -> str | None:
        return envoy_error(value)


class XdsObservation(XdsSync):
    """Only explicit, timestamped ACK/NACK events can advance the stored snapshot."""

    @model_validator(mode="after")
    def validate_event(self) -> "XdsObservation":
        if self.status == "acked" and not self.last_ack_at:
            raise ValueError("An ACK requires last_ack_at")
        if self.status == "nacked" and not self.last_nack_at:
            raise ValueError("A NACK requires last_nack_at")
        if self.last_ack_at and self.last_nack_at:
            if self.status == "acked" and self.last_ack_at <= self.last_nack_at:
                raise ValueError("ACK must be the latest event")
            if self.status == "nacked" and self.last_nack_at <= self.last_ack_at:
                raise ValueError("NACK must be the latest event")
        return self


def xds_state(data: dict | None) -> XdsSync:
    raw = (data or {}).get("xds_sync")
    try:
        state = XdsSync.model_validate(raw) if raw else XdsSync()
    except ValidationError:
        return XdsSync()
    if state.status == "unknown":
        return XdsSync()
    if not state.last_ack_at:
        state.current_version = None
    if not state.last_nack_at:
        state.last_nack_version = state.last_nack_reason = None
    if state.status != "pending":
        if state.latest_event_is_nack:
            state.status = "nacked"
        else:
            state.status = "acked" if state.last_ack_at else "unknown"
    return state


def merge_xds(
    data: dict | None, event: XdsObservation | None = None, *, pending: bool = False, confirmed_retry: bool = False
) -> dict:
    """Merge a single event. Versions are opaque and only the event clock orders updates."""
    state = xds_state(data)
    if pending:
        state.status = "pending"
    elif event and event.status in ("acked", "nacked"):
        at = event.last_ack_at if event.status == "acked" else event.last_nack_at
        if not at or any(t and t >= at for t in (state.last_ack_at, state.last_nack_at)):
            # Connect can apply a new generation without publishing a new snapshot.
            # Only clear the wait for the same ACK. Never replace the stored event.
            if (
                confirmed_retry
                and state.status == "pending"
                and event.status == "acked"
                and at == state.last_ack_at
                and (not state.last_nack_at or state.last_nack_at < at)
                and event.current_version in (None, state.current_version)
            ):
                state.status = "acked"
                return {**(data or {}), "xds_sync": state.model_dump(mode="json")}
            return data or {}
        if event.status == "acked":
            state.last_ack_at = at
            if event.current_version:
                state.current_version = event.current_version
        else:
            state.last_nack_at = at
            state.last_nack_version = event.last_nack_version
            state.last_nack_reason = event.last_nack_reason
        state.status = event.status
    else:
        return data or {}
    return {**(data or {}), "xds_sync": state.model_dump(mode="json")}


def http_endpoints(endpoints: dict | None) -> dict | None:
    """Refuse a URL that is not http(s). A response takes its ui_url from here when the gateway has none."""
    for name, url in build_endpoints(endpoints=endpoints).items():
        if not is_valid_http_url(url):
            raise ValueError(f"{name} must be an http or https URL")
    return endpoints


class GatewayInstanceCreate(BaseModel):
    """Schema for creating a new gateway instance."""

    name: str = Field(..., max_length=255, description="Unique identifier (e.g. 'webmethods-prod')")
    display_name: str = Field(..., max_length=255)
    gateway_type: str = Field(..., description="webmethods, kong, apigee, aws_apigateway, stoa")
    environment: str = Field(..., max_length=50, description="dev, staging, prod")
    tenant_id: str | None = Field(None, max_length=255, description="null = platform-wide")
    base_url: str = Field(..., max_length=500, description="Admin API URL")
    target_gateway_url: str | None = Field(
        None, max_length=500, description="URL of the third-party gateway managed by Link/Connect"
    )
    public_url: str | None = Field(None, max_length=500, description="Public DNS URL for runtime APIs")
    ui_url: str | None = Field(None, max_length=500, description="Third-party gateway web UI URL")
    endpoints: dict = Field(default_factory=dict, description="Logical endpoint map: public/internal/admin/health")
    deployment_mode: GatewayDeploymentModeLiteral | None = Field(
        None, description="Canonical topology: edge, connect, or sidecar"
    )
    target_gateway_type: GatewayTargetGatewayTypeLiteral | None = Field(
        None, description="Gateway technology fronted or controlled by STOA"
    )
    topology: GatewayTopologyLiteral | None = Field(
        None, description="Execution topology: native-edge, remote-agent, or same-pod"
    )
    auth_config: dict = Field(default_factory=dict, description="Auth config: {type, vault_path, ...}")
    capabilities: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)

    _check_base_url = field_validator("base_url")(required_http_url)
    _check_urls = field_validator("target_gateway_url", "public_url", "ui_url")(optional_http_url)
    _check_endpoints = field_validator("endpoints")(http_endpoints)


class GatewayInstanceUpdate(BaseModel):
    """Schema for updating a gateway instance."""

    display_name: str | None = Field(None, max_length=255)
    base_url: str | None = Field(None, max_length=500)
    target_gateway_url: str | None = Field(None, max_length=500)
    public_url: str | None = Field(None, max_length=500)
    ui_url: str | None = Field(None, max_length=500)
    endpoints: dict | None = None
    deployment_mode: GatewayDeploymentModeLiteral | None = None
    target_gateway_type: GatewayTargetGatewayTypeLiteral | None = None
    topology: GatewayTopologyLiteral | None = None
    auth_config: dict | None = None
    capabilities: list[str] | None = None
    tags: list[str] | None = None
    environment: str | None = Field(None, max_length=50)
    protected: bool | None = Field(None, description="Toggle deletion protection")
    enabled: bool | None = Field(None, description="Enable/disable gateway for deployments")
    visibility: dict | None = Field(None, description="Restrict visibility to specific tenants (null = all)")

    _check_base_url = field_validator("base_url")(required_http_url)
    _check_urls = field_validator("target_gateway_url", "public_url", "ui_url")(optional_http_url)
    _check_endpoints = field_validator("endpoints")(http_endpoints)


class GatewayVisibility(BaseModel):
    """Visibility restriction for a gateway instance."""

    tenant_ids: list[str] = Field(..., min_length=1, description="Tenant IDs that can see this gateway")


class GatewayInstanceResponse(BaseModel):
    """Schema for gateway instance in API responses."""

    id: UUID
    name: str
    display_name: str
    gateway_type: GatewayTypeLiteral
    environment: str
    tenant_id: str | None
    base_url: str
    target_gateway_url: str | None = Field(
        None, description="URL of the third-party gateway managed by this Link/Connect instance"
    )
    public_url: str | None = Field(None, description="Public DNS URL of this gateway (e.g. https://mcp.gostoa.dev)")
    ui_url: str | None = Field(
        None, description="Web UI URL of the third-party gateway (e.g. webMethods console at :9072)"
    )
    endpoints: dict = Field(default_factory=dict, description="Logical endpoint map: public/internal/admin/health")
    deployment_mode: GatewayDeploymentModeLiteral | None = Field(
        None, description="Canonical topology: edge, connect, or sidecar"
    )
    target_gateway_type: GatewayTargetGatewayTypeLiteral | None = Field(
        None, description="Gateway technology fronted or controlled by STOA"
    )
    topology: GatewayTopologyLiteral | None = Field(
        None, description="Execution topology: native-edge, remote-agent, or same-pod"
    )
    auth_config: dict
    status: GatewayStatusLiteral
    last_health_check: datetime | None
    health_details: dict | None
    xds_sync: XdsSync | None = Field(None, exclude_if=lambda value: value is None)
    capabilities: list[str]
    version: str | None
    tags: list[str]
    mode: GatewayModeLiteral | None = Field(
        None, description="STOA Gateway mode: edge-mcp, sidecar, proxy, shadow, connect"
    )
    protected: bool = Field(False, description="Whether this gateway is protected from deletion")
    enabled: bool = Field(True, description="Whether this gateway accepts deployments and syncs")
    visibility: dict | None = Field(None, description="Visibility restriction: {tenant_ids: [...]} or null (all)")
    source: GatewaySourceLiteral = Field(
        "self_register",
        description="Source of truth for this gateway entry — argocd (GitOps-managed), "
        "self_register (auto-announced via /v1/gateways/register) or manual (admin CLI)",
    )
    deleted_at: datetime | None = Field(None, description="Soft-delete timestamp (null = active)")
    deleted_by: str | None = Field(None, description="User ID who deleted this gateway")
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_validator("capabilities", "tags", mode="before")
    @classmethod
    def coerce_to_list(cls, v: object) -> list[str]:
        """Handle JSONB columns that may be stored as dict instead of list."""
        if isinstance(v, dict):
            return [k for k, val in v.items() if val]
        if v is None:
            return []
        if not isinstance(v, list):
            return [str(v)]
        return list(v)

    @field_validator("endpoints", mode="before")
    @classmethod
    def coerce_to_dict(cls, v: object) -> dict:
        """Handle NULL JSONB or non-dict drift without failing whole list responses."""
        return v if isinstance(v, dict) else {}

    @field_validator("deployment_mode", "target_gateway_type", "topology", mode="before")
    @classmethod
    def coerce_topology_literal(cls, v: object) -> str | None:
        """Treat absent legacy ORM/mock attributes as missing so normalization can backfill them."""
        return v if isinstance(v, str) else None

    @field_validator("xds_sync", mode="before")
    @classmethod
    def ignore_unmapped_xds(cls, value: object) -> object:
        return value if isinstance(value, (dict, XdsSync)) else None

    @model_validator(mode="after")
    def fill_canonical_topology(self) -> "GatewayInstanceResponse":
        """Backfill canonical topology for rows created before CAB-2173 migration."""
        normalized = normalize_gateway_topology(
            gateway_type=self.gateway_type,
            mode=self.mode,
            source=self.source,
            deployment_mode=self.deployment_mode,
            target_gateway_type=self.target_gateway_type,
            topology=self.topology,
            health_details=self.health_details,
            endpoints=self.endpoints,
            base_url=self.base_url,
            public_url=self.public_url,
            ui_url=self.ui_url,
            target_gateway_url=self.target_gateway_url,
            tags=self.tags,
            name=self.name,
        )
        self.deployment_mode = normalized.deployment_mode  # type: ignore[assignment]
        self.target_gateway_type = normalized.target_gateway_type  # type: ignore[assignment]
        self.topology = normalized.topology  # type: ignore[assignment]
        self.xds_sync = xds_state(self.health_details) if normalized.target_gateway_type == "envoy" else None
        if self.health_details:
            self.health_details = dict(self.health_details)
            self.health_details.pop("_target_unknown", None)
            if self.health_details.pop("xds_sync", None) is not None and self.xds_sync:
                self.health_details["xds_sync"] = self.xds_sync.model_dump(mode="json")
        self.endpoints = normalized.endpoints
        self.public_url = self.public_url or endpoint_value(self.endpoints, "public_url")
        self.ui_url = self.ui_url or endpoint_value(self.endpoints, "ui_url")
        self.target_gateway_url = self.target_gateway_url or endpoint_value(self.endpoints, "target_gateway_url")
        return self

    @field_validator("mode", mode="before")
    @classmethod
    def coerce_mode(cls, v: object) -> str | None:
        """Coerce unknown ``mode`` values to ``None`` instead of 500ing the response.

        ``mode`` is a free-form ``String(50)`` on the ORM (`models/gateway_instance.py:105`),
        so drift between stored values and the Literal whitelist is possible. A bad row
        must not nuke the whole list endpoint — log + return ``None`` so the UI can
        surface the other gateways.
        """
        if v is None or v == "":
            return None
        if v in get_args(GatewayModeLiteral):
            return v  # type: ignore[return-value]
        logger.warning("Unknown gateway mode — coerced to None. Update GatewayModeLiteral if this is valid.")
        return None

    @field_validator("source", mode="before")
    @classmethod
    def coerce_source(cls, v: object) -> str:
        """Coerce unknown ``source`` values to ``"manual"`` instead of 500ing.

        ``source`` is a free-form ``String(50)`` on the ORM with a ``self_register``
        default. Unknown values (drift, manual inserts) fall back to ``"manual"``.
        """
        if v in get_args(GatewaySourceLiteral):
            return v  # type: ignore[return-value]
        logger.warning("Unknown gateway source — coerced to 'manual'. Update GatewaySourceLiteral if this is valid.")
        return "manual"


class GatewayHealthCheckResponse(BaseModel):
    """Schema for health check result."""

    status: str
    details: dict | None = None
    gateway_name: str
    gateway_type: str


# =========================================================================
# Gateway Mode Statistics (ADR-024)
# =========================================================================


class ModeStatItem(BaseModel):
    """Statistics for a single gateway mode."""

    mode: str
    total: int
    online: int
    offline: int
    degraded: int


class GatewayModeStats(BaseModel):
    """Gateway statistics grouped by mode."""

    modes: list[ModeStatItem]
    total_gateways: int


# =========================================================================
# Gateway Deployment Schemas
# =========================================================================


class GatewayDeploymentCreate(BaseModel):
    """Schema for deploying an API to gateway(s)."""

    api_catalog_id: UUID
    gateway_instance_ids: list[UUID] = Field(..., min_length=1)


class GatewayDeploymentResponse(BaseModel):
    """Schema for deployment in API responses."""

    id: UUID
    api_catalog_id: UUID
    gateway_instance_id: UUID
    desired_state: dict
    desired_source: str | None = None
    git_sync_status: str | None = None
    desired_commit_sha: str | None = None
    desired_git_path: str | None = None
    desired_at: datetime
    target_gateway_type: Literal["envoy"] | None = Field(None, exclude_if=lambda value: value is None)
    xds_sync: XdsSync | None = Field(None, exclude_if=lambda value: value is None)
    actual_state: dict | None = None
    actual_at: datetime | None = None
    sync_status: str
    last_sync_attempt: datetime | None = None
    last_sync_success: datetime | None = None
    sync_error: str | None = None
    sync_attempts: int
    sync_steps: list[dict] | None = None
    gateway_resource_id: str | None = None
    created_at: datetime
    updated_at: datetime
    # Joined from GatewayInstance (populated by list queries, absent on single-object endpoints)
    gateway_name: str | None = None
    gateway_display_name: str | None = None
    gateway_type: str | None = None
    gateway_environment: str | None = None

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="after")
    def project_xds(self) -> "GatewayDeploymentResponse":
        target = self.desired_state.get("target_gateway_type")
        observed = self.actual_state is not None and "xds_sync" in self.actual_state
        if target != "envoy" and not (target is None and observed):
            if self.actual_state and observed:
                self.actual_state = {k: v for k, v in self.actual_state.items() if k != "xds_sync"}
            self.target_gateway_type = self.xds_sync = None
            return self

        self.target_gateway_type = "envoy"
        self.xds_sync = xds_state(self.actual_state)
        if self.actual_state and observed:
            self.actual_state = {**self.actual_state, "xds_sync": self.xds_sync.model_dump(mode="json")}
        self.sync_error = envoy_error(self.sync_error)
        if self.sync_steps:
            self.sync_steps = envoy_steps(self.sync_steps)
        return self


class DeploymentStatusSummary(BaseModel):
    """Sync status counts for the dashboard."""

    pending: int = 0
    syncing: int = 0
    synced: int = 0
    drifted: int = 0
    error: int = 0
    deleting: int = 0
    total: int = 0


class ConsoleGatewayTarget(BaseModel):
    """Gateway target details for the Console API deployments table."""

    id: UUID
    name: str
    display_name: str
    environment: str
    deployment_mode: GatewayDeploymentModeLiteral = Field(
        ..., description="Canonical topology: edge, connect, or sidecar"
    )
    target_gateway_type: str = Field(..., description="Gateway technology: stoa, kong, webmethods, gravitee, ...")
    topology: GatewayTopologyLiteral = Field(..., description="Execution topology: native-edge, remote-agent, same-pod")
    source: str = Field(..., description="Gateway source of truth: argocd, self_register, or manual")


class ConsoleDeploymentRow(BaseModel):
    """Aggregated deployment row for /api-deployments.

    Deployment status and gateway health are intentionally separate axes.
    A previously synced route can stay synced while its gateway is offline.
    """

    deployment_id: UUID
    api_catalog_id: UUID
    api_id: str
    api_name: str
    tenant_id: str
    environment: str
    desired_state: dict
    desired_source: str = Field(..., description="Configuration source: git, db_shortcut, or unknown")
    git_sync_status: str = Field(
        ...,
        description="Catalog freshness: up_to_date, missing_commit, git_sync_disabled, or unknown",
    )
    desired_commit_sha: str | None = None
    desired_git_path: str | None = None
    gateway_target: ConsoleGatewayTarget
    deployment_status: str
    gateway_health: str
    xds_sync: XdsSync | None = Field(None, exclude_if=lambda value: value is None)
    last_ack: datetime | None = None
    promotion_state: str | None = None
    sync_error: str | None = None


class PaginatedConsoleDeployments(BaseModel):
    """Paginated Console deployment contract."""

    items: list[ConsoleDeploymentRow]
    total: int
    page: int
    page_size: int


# =========================================================================
# Pagination
# =========================================================================


class PaginatedGatewayInstances(BaseModel):
    """Paginated list of gateway instances."""

    items: list[GatewayInstanceResponse]
    total: int
    page: int
    page_size: int


class PaginatedGatewayDeployments(BaseModel):
    """Paginated list of gateway deployments."""

    items: list[GatewayDeploymentResponse]
    total: int
    page: int
    page_size: int
