"""
CAB-1104 / CAB-1475: Audit Trail Router

Provides audit log retrieval and export functionality:
- List audit entries with filters (PostgreSQL primary, OpenSearch fallback)
- Export to CSV or JSON
- View security events
- Tenant isolation enforcement
- Global summary (cpi-admin only)
- Transfer audit chain verification (CAB-3148, stateless)

Data sources (priority order):
1. PostgreSQL audit_events table (compliance-grade, DORA/NIS2 retention)
2. OpenSearch audit-* index (analytics/search)
3. In-memory demo data (last resort)
"""

import csv
import io
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import User, get_current_user, require_tenant_access
from ..auth.rbac import require_role
from ..config import settings
from ..database import get_db
from ..opensearch.opensearch_integration import OpenSearchService
from ..services.audit_service import AuditService, resolve_actor
from ..services.transfer_audit import VerificationIssue, verify_transfer_chain

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/audit", tags=["Audit"])


# =============================================================================
# Models
# =============================================================================


class AuditEntry(BaseModel):
    """An audit log entry."""

    id: str
    timestamp: datetime
    tenant_id: str
    user_id: str | None
    user_email: str | None
    user_display_name: str | None = None
    user_resolved: bool = False
    action: str
    resource_type: str
    resource_id: str | None
    status: str  # success, failure, blocked
    client_ip: str | None
    user_agent: str | None
    details: dict[str, Any] | None
    request_id: str | None
    is_synthetic: bool = False


class AuditListResponse(BaseModel):
    """Response for audit list endpoint."""

    entries: list[AuditEntry]
    total: int
    page: int
    page_size: int
    has_more: bool
    source: str | None = None
    warning: str | None = None


class AuditStatsResponse(BaseModel):
    """Response for audit statistics endpoint."""

    total_events: int
    success_count: int
    failed_count: int
    unique_actors: int
    by_action: dict[str, int]
    by_status: dict[str, int]
    window_start: datetime
    window_end: datetime
    source: str | None = None
    warning: str | None = None


class AuditActionCount(BaseModel):
    """Distinct audit action count."""

    action: str
    count: int


class AuditActionsResponse(BaseModel):
    """Response for audit action filter endpoint."""

    actions: list[AuditActionCount]
    window_start: datetime
    window_end: datetime
    source: str | None = None
    warning: str | None = None


class SecurityEvent(BaseModel):
    """A security-related audit event."""

    id: str
    timestamp: datetime
    tenant_id: str
    event_type: str  # auth_failure, policy_violation, rate_limit, cross_tenant
    severity: str  # info, warning, critical
    user_id: str | None
    client_ip: str | None
    description: str
    details: dict[str, Any] | None


class SecurityEventsResponse(BaseModel):
    """Response for security events endpoint."""

    events: list[SecurityEvent]
    total: int
    summary: dict[str, int]


class PiiErasureResponse(BaseModel):
    """Response for GDPR Article 17 PII erasure (CAB-1794)."""

    user_id: str
    erasure_id: str
    os_records_deleted: int
    scope_actor_ids: list[str]
    scope_event_ids: list[str]


MAX_TRANSFER_VERIFY_EVENTS = 1000
"""Maximum number of events accepted by ``POST /v1/audit/transfers/verify``."""

MAX_TRANSFER_VERIFY_BODY_BYTES = 1024 * 1024
"""Maximum request body size, in bytes, accepted by ``POST /v1/audit/transfers/verify``."""

_MAX_VERIFY_ERROR_CHARS = 500

HeadHash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class TransferChainVerifyRequest(BaseModel):
    """A serialized transfer journal to verify (CAB-3148).

    ``events`` use the format of ``src.services.transfer_audit``: the JSON objects
    produced by ``TransferEvent.to_dict()`` or one line of ``to_jsonl()`` each.
    """

    model_config = ConfigDict(extra="forbid")

    events: list[dict[str, Any]] = Field(max_length=MAX_TRANSFER_VERIFY_EVENTS)
    expected_head_hash: HeadHash | None = Field(
        default=None,
        description="event_hash of the last event, recorded independently of the journal",
    )


class TransferChainVerifyResponse(BaseModel):
    """Verdict of a transfer chain verification.

    ``transfer_id``, ``head_hash`` and ``clock_sources`` are only filled for a valid
    chain. ``error`` describes the first issue found, followed by the number of
    further issues.
    """

    valid: bool
    event_count: int
    transfer_id: str | None
    head_hash: str | None
    clock_sources: list[str]
    error: str | None


def _is_synthetic_details(details: dict[str, Any] | None) -> bool:
    """Return true for audit fixture rows marked in details JSONB."""
    if not isinstance(details, dict):
        return False
    return (
        details.get("synthetic") is True
        and details.get("source") == "seed"
        and details.get("fixture_batch") == "observability-data-visibility-2026-05-09"
    )


# =============================================================================
# In-Memory Audit Store (for demo - production uses PostgreSQL)
# =============================================================================

# Demo audit data
_demo_audit_entries: list[dict[str, Any]] = []
_demo_security_events: list[dict[str, Any]] = []


def _init_demo_data():
    """Initialize demo audit data."""
    if _demo_audit_entries:
        return

    now = datetime.now(UTC)

    # Generate demo audit entries
    actions = [
        ("api_call", "tool", "oasis_github_list_issues", "success"),
        ("api_call", "tool", "oasis_ml_sentiment", "success"),
        ("api_call", "tool", "oasis_slack_notify", "success"),
        ("authentication", "user", None, "success"),
        ("api_call", "tool", "high-five_crypto_prices", "success"),
        ("rate_limit_exceeded", "tenant", "ioi", "blocked"),
        ("api_call", "tool", "oasis_ml_classify", "success"),
        ("authentication", "user", None, "failure"),
        ("policy_check", "api", "billing-api", "success"),
        ("subscription_created", "subscription", "sub-123", "success"),
    ]

    tenants = ["oasis", "high-five", "ioi"]
    users = [
        ("user-001", "alice@oasis.com"),
        ("user-002", "bob@highfive.com"),
        ("user-003", "charlie@ioi.com"),
    ]

    for i, (action, res_type, res_id, status) in enumerate(actions):
        tenant = tenants[i % len(tenants)]
        user_id, email = users[i % len(users)]

        _demo_audit_entries.append(
            {
                "id": f"audit-{i:04d}",
                "timestamp": (now - timedelta(hours=i * 2)).isoformat(),
                "tenant_id": tenant,
                "user_id": user_id,
                "user_email": email,
                "action": action,
                "resource_type": res_type,
                "resource_id": res_id,
                "status": status,
                "client_ip": f"192.168.1.{100 + i}",
                "user_agent": "Mozilla/5.0 (compatible; STOA/1.0)",
                "details": {"demo": True, "index": i},
                "request_id": f"req-{i:08x}",
            }
        )

    # Generate demo security events
    security_events = [
        ("auth_failure", "warning", "Failed login attempt"),
        ("rate_limit", "info", "Rate limit exceeded for tenant ioi"),
        ("policy_violation", "warning", "Attempted access to restricted API"),
        ("cross_tenant", "critical", "Cross-tenant access attempt blocked"),
        ("auth_failure", "warning", "Invalid token"),
    ]

    for i, (event_type, severity, description) in enumerate(security_events):
        tenant = tenants[i % len(tenants)]
        user_id, _ = users[i % len(users)]

        _demo_security_events.append(
            {
                "id": f"sec-{i:04d}",
                "timestamp": (now - timedelta(hours=i * 3)).isoformat(),
                "tenant_id": tenant,
                "event_type": event_type,
                "severity": severity,
                "user_id": user_id if event_type != "cross_tenant" else "attacker",
                "client_ip": f"10.0.0.{50 + i}",
                "description": description,
                "details": {"demo": True},
            }
        )


DEMO_SOURCE = "demo"
DEMO_WARNING = "Audit backend unavailable"


def _audit_demo_fallback_enabled() -> bool:
    return bool(settings.audit_demo_fallback_enabled)


def _empty_audit_list_response(page: int, page_size: int) -> AuditListResponse:
    return AuditListResponse(entries=[], total=0, page=page, page_size=page_size, has_more=False)


def _stats_window(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> tuple[datetime, datetime]:
    window_end = end_date or datetime.now(UTC)
    window_start = start_date or (window_end - timedelta(days=30))
    return window_start, window_end


def _filter_demo_audit_entries(
    tenant_id: str,
    *,
    action: str | None = None,
    status: str | None = None,
    resource_type: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    search: str | None = None,
) -> list[dict[str, Any]]:
    entries = [e for e in _demo_audit_entries if e["tenant_id"] == tenant_id]

    if action:
        entries = [e for e in entries if e["action"] == action]
    if status:
        entries = [e for e in entries if e["status"] == status]
    if resource_type:
        entries = [e for e in entries if e["resource_type"] == resource_type]
    if start_date:
        if start_date.tzinfo is None:
            start_date = start_date.replace(tzinfo=UTC)
        entries = [e for e in entries if datetime.fromisoformat(e["timestamp"]) >= start_date]
    if end_date:
        if end_date.tzinfo is None:
            end_date = end_date.replace(tzinfo=UTC)
        entries = [e for e in entries if datetime.fromisoformat(e["timestamp"]) <= end_date]
    if search:
        needle = search.lower()
        entries = [
            e
            for e in entries
            if any(
                needle in str(e.get(field) or "").lower()
                for field in ("action", "resource_type", "resource_id", "user_id", "user_email", "request_id")
            )
        ]

    return entries


def _demo_audit_list_response(
    tenant_id: str,
    *,
    page: int,
    page_size: int,
    action: str | None = None,
    status: str | None = None,
    resource_type: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    search: str | None = None,
) -> AuditListResponse:
    _init_demo_data()
    entries = _filter_demo_audit_entries(
        tenant_id,
        action=action,
        status=status,
        resource_type=resource_type,
        start_date=start_date,
        end_date=end_date,
        search=search,
    )

    total = len(entries)
    start_idx = (page - 1) * page_size
    end_idx = start_idx + page_size
    page_entries = entries[start_idx:end_idx]

    return AuditListResponse(
        entries=[AuditEntry(**e) for e in page_entries],
        total=total,
        page=page,
        page_size=page_size,
        has_more=end_idx < total,
        source=DEMO_SOURCE,
        warning=DEMO_WARNING,
    )


def _demo_audit_stats_response(
    tenant_id: str,
    *,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    action: str | None = None,
    status: str | None = None,
    resource_type: str | None = None,
    search: str | None = None,
) -> AuditStatsResponse:
    window_start, window_end = _stats_window(start_date=start_date, end_date=end_date)
    _init_demo_data()
    entries = _filter_demo_audit_entries(
        tenant_id,
        action=action,
        status=status,
        resource_type=resource_type,
        start_date=window_start,
        end_date=window_end,
        search=search,
    )

    by_action: dict[str, int] = {}
    by_status: dict[str, int] = {}
    actor_ids: set[str] = set()
    for entry in entries:
        by_action[entry["action"]] = by_action.get(entry["action"], 0) + 1
        by_status[entry["status"]] = by_status.get(entry["status"], 0) + 1
        if entry.get("user_id"):
            actor_ids.add(entry["user_id"])

    by_action = dict(sorted(by_action.items(), key=lambda item: (-item[1], item[0]))[:20])
    by_status = dict(sorted(by_status.items(), key=lambda item: (-item[1], item[0])))
    success_count = by_status.get("success", 0)

    return AuditStatsResponse(
        total_events=len(entries),
        success_count=success_count,
        failed_count=len(entries) - success_count,
        unique_actors=len(actor_ids),
        by_action=by_action,
        by_status=by_status,
        window_start=window_start,
        window_end=window_end,
        source=DEMO_SOURCE,
        warning=DEMO_WARNING,
    )


def _demo_audit_actions_response(tenant_id: str) -> AuditActionsResponse:
    window_start, window_end = _stats_window()
    _init_demo_data()
    entries = _filter_demo_audit_entries(tenant_id, start_date=window_start, end_date=window_end)

    by_action: dict[str, int] = {}
    for entry in entries:
        by_action[entry["action"]] = by_action.get(entry["action"], 0) + 1

    actions = [
        AuditActionCount(action=action, count=count)
        for action, count in sorted(by_action.items(), key=lambda item: (-item[1], item[0]))[:100]
    ]
    return AuditActionsResponse(
        actions=actions,
        window_start=window_start,
        window_end=window_end,
        source=DEMO_SOURCE,
        warning=DEMO_WARNING,
    )


# =============================================================================
# Endpoints
# =============================================================================


@router.get("/{tenant_id}", response_model=AuditListResponse)
@require_tenant_access
async def list_audit_entries(
    tenant_id: str,
    page: int = Query(default=1, ge=1, description="Page number"),
    page_size: int = Query(default=50, ge=1, le=500, description="Results per page"),
    action: str | None = Query(default=None, description="Filter by action"),
    status: str | None = Query(default=None, description="Filter by status"),
    resource_type: str | None = Query(default=None, description="Filter by resource type"),
    start_date: datetime | None = Query(default=None, description="Start date (ISO 8601)"),
    end_date: datetime | None = Query(default=None, description="End date (ISO 8601)"),
    search: str | None = Query(default=None, description="Search in path/resource"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AuditListResponse:
    """
    List audit entries for a tenant.

    Returns paginated audit log entries with optional filters.
    Data sources: PostgreSQL (primary) -> OpenSearch -> demo data.
    """
    # 1. Try PostgreSQL (compliance-grade source of truth)
    try:
        audit_svc = AuditService(db)
        events, total = await audit_svc.list_events(
            tenant_id,
            page=page,
            page_size=page_size,
            action=action,
            outcome=status,
            resource_type=resource_type,
            start_date=start_date,
            end_date=end_date,
            search=search,
        )
        return AuditListResponse(
            entries=[await _pg_event_to_entry(e) for e in events],
            total=total,
            page=page,
            page_size=page_size,
            has_more=(page * page_size) < total,
        )
    except Exception as e:
        logger.warning(f"PostgreSQL audit query failed: {e}")

    # 2. Try OpenSearch (analytics/search)
    service = OpenSearchService.get_instance()
    if service.client:
        try:
            result = await _query_opensearch_audit(
                service.client,
                tenant_id,
                page,
                page_size,
                action=action,
                status=status,
                resource_type=resource_type,
                start_date=start_date,
                end_date=end_date,
                search=search,
            )
            if result is not None:
                return result
        except Exception as e:
            logger.warning(f"OpenSearch query failed: {e}")

    # 3. Fallback to demo data only when explicitly enabled.
    if not _audit_demo_fallback_enabled():
        return _empty_audit_list_response(page, page_size)

    return _demo_audit_list_response(
        tenant_id,
        page=page,
        page_size=page_size,
        action=action,
        status=status,
        resource_type=resource_type,
        start_date=start_date,
        end_date=end_date,
        search=search,
    )


@router.get("/{tenant_id}/stats", response_model=AuditStatsResponse)
@require_tenant_access
async def get_audit_stats(
    tenant_id: str,
    start_date: datetime | None = Query(default=None, description="Start date (ISO 8601)"),
    end_date: datetime | None = Query(default=None, description="End date (ISO 8601)"),
    action: str | None = Query(default=None, description="Filter by action"),
    status: str | None = Query(default=None, description="Filter by status"),
    resource_type: str | None = Query(default=None, description="Filter by resource type"),
    search: str | None = Query(default=None, description="Search in path/resource"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AuditStatsResponse:
    """
    Return filtered audit aggregates for a tenant.

    Data sources: PostgreSQL (primary) -> OpenSearch -> explicit demo fallback.
    """
    try:
        audit_svc = AuditService(db)
        stats = await audit_svc.get_stats(
            tenant_id,
            start_date=start_date,
            end_date=end_date,
            action=action,
            outcome=status,
            resource_type=resource_type,
            search=search,
        )
        return AuditStatsResponse(**stats)
    except Exception as e:
        logger.warning(f"PostgreSQL audit stats query failed: {e}")

    service = OpenSearchService.get_instance()
    if service.client:
        try:
            result = await _query_opensearch_audit_stats(
                service.client,
                tenant_id,
                start_date=start_date,
                end_date=end_date,
                action=action,
                status=status,
                resource_type=resource_type,
                search=search,
            )
            if result is not None:
                return result
        except Exception as e:
            logger.warning(f"OpenSearch audit stats query failed: {e}")

    if not _audit_demo_fallback_enabled():
        window_start, window_end = _stats_window(start_date=start_date, end_date=end_date)
        return AuditStatsResponse(
            total_events=0,
            success_count=0,
            failed_count=0,
            unique_actors=0,
            by_action={},
            by_status={},
            window_start=window_start,
            window_end=window_end,
        )

    return _demo_audit_stats_response(
        tenant_id,
        start_date=start_date,
        end_date=end_date,
        action=action,
        status=status,
        resource_type=resource_type,
        search=search,
    )


@router.get("/{tenant_id}/actions", response_model=AuditActionsResponse)
@require_tenant_access
async def get_audit_actions(
    tenant_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AuditActionsResponse:
    """
    Return the top 100 distinct actions for a tenant over the last 30 days.

    Data sources: PostgreSQL (primary) -> OpenSearch -> explicit demo fallback.
    """
    try:
        audit_svc = AuditService(db)
        actions_result = await audit_svc.get_actions(tenant_id)
        return AuditActionsResponse(**actions_result)
    except Exception as e:
        logger.warning(f"PostgreSQL audit actions query failed: {e}")

    service = OpenSearchService.get_instance()
    if service.client:
        try:
            os_result = await _query_opensearch_audit_actions(service.client, tenant_id)
            if os_result is not None:
                return os_result
        except Exception as e:
            logger.warning(f"OpenSearch audit actions query failed: {e}")

    if not _audit_demo_fallback_enabled():
        window_start, window_end = _stats_window()
        return AuditActionsResponse(actions=[], window_start=window_start, window_end=window_end)

    return _demo_audit_actions_response(tenant_id)


@router.get("/{tenant_id}/export/csv")
@require_tenant_access
async def export_audit_csv(
    tenant_id: str,
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    limit: int = Query(default=10000, ge=1, le=50000, description="Max rows"),
    user: User = Depends(require_role(["cpi-admin", "tenant-admin"])),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """
    Export audit log entries as CSV.

    Returns a CSV file with all audit entries for the tenant.
    Data source: PostgreSQL (primary) -> demo data fallback.
    """
    # Try PostgreSQL
    rows: list[dict[str, Any]] = []
    try:
        audit_svc = AuditService(db)
        events = await audit_svc.export_events(
            tenant_id,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
        )
        rows = [_pg_event_to_dict(e) for e in events]
    except Exception as e:
        logger.warning(f"PostgreSQL export failed: {e}")

    # Fallback to demo data only when explicitly enabled.
    if not rows and _audit_demo_fallback_enabled():
        _init_demo_data()
        rows = _filter_demo_audit_entries(tenant_id, start_date=start_date, end_date=end_date)[:limit]

    # Generate CSV
    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(
        [
            "ID",
            "Timestamp",
            "Tenant",
            "User ID",
            "User Email",
            "Action",
            "Resource Type",
            "Resource ID",
            "Status",
            "Client IP",
            "Request ID",
            "Is Synthetic",
        ]
    )

    for entry in rows:
        writer.writerow(
            [
                entry.get("id"),
                entry.get("timestamp"),
                entry.get("tenant_id"),
                entry.get("user_id"),
                entry.get("user_email"),
                entry.get("action"),
                entry.get("resource_type"),
                entry.get("resource_id"),
                entry.get("status"),
                entry.get("client_ip"),
                entry.get("request_id"),
                entry.get("is_synthetic", False),
            ]
        )

    csv_content = output.getvalue()

    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={
            "Content-Disposition": (
                f'attachment; filename="audit_{tenant_id}_{datetime.now(UTC).strftime("%Y%m%d")}.csv"'
            )
        },
    )


@router.get("/{tenant_id}/export/json")
@require_tenant_access
async def export_audit_json(
    tenant_id: str,
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    limit: int = Query(default=10000, ge=1, le=50000, description="Max rows"),
    user: User = Depends(require_role(["cpi-admin", "tenant-admin"])),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """
    Export audit log entries as JSON.

    Returns a JSON file with all audit entries for the tenant.
    Data source: PostgreSQL (primary) -> demo data fallback.
    """
    # Try PostgreSQL
    rows: list[dict[str, Any]] = []
    try:
        audit_svc = AuditService(db)
        events = await audit_svc.export_events(
            tenant_id,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
        )
        rows = [_pg_event_to_dict(e) for e in events]
    except Exception as e:
        logger.warning(f"PostgreSQL export failed: {e}")

    # Fallback to demo data only when explicitly enabled.
    if not rows and _audit_demo_fallback_enabled():
        _init_demo_data()
        rows = _filter_demo_audit_entries(tenant_id, start_date=start_date, end_date=end_date)[:limit]

    export_data = {
        "tenant_id": tenant_id,
        "exported_at": datetime.now(UTC).isoformat(),
        "total_entries": len(rows),
        "entries": [{**row, "is_synthetic": row.get("is_synthetic", False)} for row in rows],
    }

    json_content = json.dumps(export_data, indent=2, default=str)

    return Response(
        content=json_content,
        media_type="application/json",
        headers={
            "Content-Disposition": (
                f'attachment; filename="audit_{tenant_id}_{datetime.now(UTC).strftime("%Y%m%d")}.json"'
            )
        },
    )


@router.get("/{tenant_id}/security", response_model=SecurityEventsResponse)
@require_tenant_access
async def get_security_events(
    tenant_id: str,
    severity: str | None = Query(default=None, description="Filter by severity"),
    event_type: str | None = Query(default=None, description="Filter by event type"),
    limit: int = Query(default=100, ge=1, le=1000, description="Maximum events to return"),
    user: User = Depends(require_role(["cpi-admin", "tenant-admin"])),
) -> SecurityEventsResponse:
    """
    Get security events for a tenant.

    Returns security-related audit events including:
    - Authentication failures
    - Rate limit violations
    - Policy violations
    - Cross-tenant access attempts
    """
    # Try OpenSearch first (real security events)
    service = OpenSearchService.get_instance()
    if service.client:
        try:
            result = await _query_opensearch_security(
                service.client,
                tenant_id,
                limit,
                severity=severity,
                event_type=event_type,
            )
            if result is not None:
                return result
        except Exception as e:
            logger.warning(f"OpenSearch security query failed, falling back to demo: {e}")

    # Fallback to demo data only when explicitly enabled.
    if not _audit_demo_fallback_enabled():
        return SecurityEventsResponse(events=[], total=0, summary={})

    _init_demo_data()

    events = [e for e in _demo_security_events if e["tenant_id"] == tenant_id]

    if severity:
        events = [e for e in events if e["severity"] == severity]
    if event_type:
        events = [e for e in events if e["event_type"] == event_type]

    events = events[:limit]

    summary: dict[str, int] = {}
    for event in events:
        event_type_key = event["event_type"]
        summary[event_type_key] = summary.get(event_type_key, 0) + 1

    return SecurityEventsResponse(
        events=[SecurityEvent(**e) for e in events],
        total=len(events),
        summary=summary,
    )


@router.get("/{tenant_id}/isolation-test")
@require_tenant_access
async def test_tenant_isolation(
    tenant_id: str,
    target_tenant: str = Query(..., description="Tenant to attempt access to"),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Test tenant isolation.

    Attempts to access another tenant's data and returns whether
    it was blocked (expected behavior for proper isolation).
    """
    if tenant_id != target_tenant:
        logger.warning(
            f"Cross-tenant access attempt: {tenant_id} -> {target_tenant}",
            extra={
                "user_id": user.id,
                "source_tenant": tenant_id,
                "target_tenant": target_tenant,
            },
        )

        _demo_security_events.append(
            {
                "id": f"sec-{len(_demo_security_events):04d}",
                "timestamp": datetime.now(UTC).isoformat(),
                "tenant_id": tenant_id,
                "event_type": "cross_tenant",
                "severity": "critical",
                "user_id": user.id,
                "client_ip": "demo",
                "description": (f"Cross-tenant access attempt from {tenant_id} to {target_tenant}"),
                "details": {"target_tenant": target_tenant, "blocked": True},
            }
        )

        raise HTTPException(
            status_code=403,
            detail={
                "error": "tenant_isolation_violation",
                "message": (f"Access denied: Cannot access tenant '{target_tenant}' from tenant '{tenant_id}'"),
                "source_tenant": tenant_id,
                "target_tenant": target_tenant,
                "blocked": True,
            },
        )

    return {
        "status": "allowed",
        "message": "Same tenant access is permitted",
        "tenant_id": tenant_id,
    }


@router.delete("/users/{user_id}/pii", response_model=PiiErasureResponse)
async def erase_user_pii(
    user_id: str,
    tenant_id: str | None = Query(default=None, description="Scope erasure to a specific tenant"),
    user: User = Depends(require_role(["cpi-admin"])),
    db: AsyncSession = Depends(get_db),
) -> PiiErasureResponse:
    """
    GDPR Article 17 — Right to Erasure (CAB-1794).

    Records DPO-approved audit pseudonymization metadata without mutating
    PostgreSQL audit rows, and deletes matching documents from OpenSearch.

    Requires cpi-admin role. Creates a meta-audit record of the erasure.
    """
    audit_svc = AuditService(db)

    # 1. Record PostgreSQL pseudonymization metadata. The audit_events source table is never updated.
    pg_result = await audit_svc.erase_user_pii(
        user_id,
        dpo_approver_id=user.id,
        legal_basis="GDPR Art.17 with DORA Art.11 audit retention reconciliation (CAB-2226)",
        redaction_map={
            "actor_id": "pseudo:<sha256>",
            "actor_email": None,
            "client_ip": None,
            "user_agent": None,
        },
    )

    # 2. Delete from OpenSearch
    os_deleted = 0
    service = OpenSearchService.get_instance()
    if service.client:
        try:
            query_body: dict = {"query": {"term": {"actor.id": user_id}}}
            if tenant_id:
                query_body = {
                    "query": {
                        "bool": {
                            "must": [
                                {"term": {"actor.id": user_id}},
                                {"term": {"actor.tenant_id": tenant_id}},
                            ]
                        }
                    }
                }
            os_resp = await service.client.delete_by_query(index="audit*", body=query_body)
            os_deleted = os_resp.get("deleted", 0)
        except Exception as e:
            logger.warning(f"OpenSearch PII erasure failed for user {user_id}: {e}")

    # 3. Meta-audit: record the erasure itself
    try:
        await audit_svc.record_event(
            tenant_id=tenant_id or "global",
            action="gdpr.erasure",
            method="DELETE",
            path=f"/v1/audit/users/{user_id}/pii",
            resource_type="user_pii",
            resource_id=user_id,
            actor_id=user.id,
            actor_email=getattr(user, "email", None),
            outcome="success",
            details={
                "erasure_id": pg_result["erasure_id"],
                "os_records_deleted": os_deleted,
                "scope_actor_ids": pg_result["scope_actor_ids"],
                "scope_event_ids": pg_result["scope_event_ids"],
            },
        )
        await db.commit()
    except Exception as e:
        logger.error(f"Failed to record GDPR erasure meta-audit: {e}")
        await db.commit()

    return PiiErasureResponse(
        user_id=user_id,
        erasure_id=pg_result["erasure_id"],
        os_records_deleted=os_deleted,
        scope_actor_ids=pg_result["scope_actor_ids"],
        scope_event_ids=pg_result["scope_event_ids"],
    )


@router.get("/global/summary")
async def get_global_audit_summary(
    user: User = Depends(require_role(["cpi-admin"])),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Get global audit summary (cpi-admin only).

    Returns aggregated audit statistics across all tenants.
    Data source: PostgreSQL (primary) -> demo data fallback.
    """

    # Try PostgreSQL
    try:
        audit_svc = AuditService(db)
        summary = await audit_svc.get_summary()
        if summary["total"] > 0:
            return {
                "total_audit_entries": summary["total"],
                "by_outcome": summary["by_outcome"],
                "by_action": summary["by_action"],
                "generated_at": datetime.now(UTC).isoformat(),
                "source": "postgresql",
            }
    except Exception as e:
        logger.warning(f"PostgreSQL summary failed: {e}")

    # Fallback to demo data only when explicitly enabled.
    if not _audit_demo_fallback_enabled():
        return {
            "total_audit_entries": 0,
            "total_security_events": 0,
            "entries_by_tenant": {},
            "entries_by_action": {},
            "security_by_severity": {"info": 0, "warning": 0, "critical": 0},
            "generated_at": datetime.now(UTC).isoformat(),
            "source": "none",
        }

    _init_demo_data()

    total_entries = len(_demo_audit_entries)
    total_security = len(_demo_security_events)

    by_tenant: dict[str, int] = {}
    for entry in _demo_audit_entries:
        tenant = entry["tenant_id"]
        by_tenant[tenant] = by_tenant.get(tenant, 0) + 1

    by_action: dict[str, int] = {}
    for entry in _demo_audit_entries:
        action_key = entry["action"]
        by_action[action_key] = by_action.get(action_key, 0) + 1

    security_by_severity: dict[str, int] = {"info": 0, "warning": 0, "critical": 0}
    for event in _demo_security_events:
        sev = event["severity"]
        security_by_severity[sev] = security_by_severity.get(sev, 0) + 1

    return {
        "total_audit_entries": total_entries,
        "total_security_events": total_security,
        "entries_by_tenant": by_tenant,
        "entries_by_action": by_action,
        "security_by_severity": security_by_severity,
        "generated_at": datetime.now(UTC).isoformat(),
        "source": "demo",
    }


# =============================================================================
# Transfer Audit Chain Verification (CAB-3148)
# =============================================================================


async def _read_bounded_body(request: Request, limit: int) -> bytes:
    """Read the request body, refusing it with 413 once it exceeds ``limit`` bytes."""
    too_large = HTTPException(status_code=413, detail=f"Request body exceeds {limit} bytes")
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            declared_size = int(declared)
        except ValueError:
            declared_size = 0  # Unusable header: the streamed length below still applies.
        if declared_size > limit:
            raise too_large
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise too_large
    return bytes(body)


def _verification_error(issues: tuple[VerificationIssue, ...]) -> str | None:
    """Describe the first issue, bounded in length, and count the others."""
    if not issues:
        return None
    message = str(issues[0])
    if len(message) > _MAX_VERIFY_ERROR_CHARS:
        message = message[: _MAX_VERIFY_ERROR_CHARS - 3] + "..."
    if len(issues) > 1:
        message += f" (+{len(issues) - 1} more issue(s))"
    return message


@router.post(
    "/transfers/verify",
    response_model=TransferChainVerifyResponse,
    dependencies=[Depends(require_role(["cpi-admin", "tenant-admin"]))],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": TransferChainVerifyRequest.model_json_schema()}},
        }
    },
    responses={
        413: {"description": f"Request body larger than {MAX_TRANSFER_VERIFY_BODY_BYTES} bytes"},
        422: {"description": "Malformed request body or more than the allowed number of events"},
    },
)
async def verify_transfer_audit_chain(request: Request) -> TransferChainVerifyResponse:
    """
    Verify a hash-chained transfer journal (CAB-3148).

    Checks the chain with ``verify_transfer_chain`` without storing it. An invalid
    chain is not a request error: the response is 200 with ``valid=false`` and a
    description of the first issue. Requires cpi-admin or tenant-admin.
    """
    # The body is read here, after authorization, so its size is bounded before parsing.
    body = await _read_bounded_body(request, MAX_TRANSFER_VERIFY_BODY_BYTES)
    try:
        payload = TransferChainVerifyRequest.model_validate_json(body)
    except ValidationError as exc:
        # Keep only location, message and type: the input may hold event contents.
        detail = [
            {"loc": error["loc"], "msg": error["msg"], "type": error["type"]}
            for error in exc.errors(include_url=False, include_input=False, include_context=False)
        ]
        raise HTTPException(status_code=422, detail=detail) from None

    result = verify_transfer_chain(payload.events, expected_head_hash=payload.expected_head_hash)
    logger.info(
        "Transfer chain verification completed: valid=%s event_count=%d issue_count=%d first_issue=%s",
        result.valid,
        result.event_count,
        len(result.issues),
        result.issues[0].code if result.issues else None,
    )

    if not result.valid:
        return TransferChainVerifyResponse(
            valid=False,
            event_count=result.event_count,
            transfer_id=None,
            head_hash=None,
            clock_sources=[],
            error=_verification_error(result.issues),
        )
    return TransferChainVerifyResponse(
        valid=True,
        event_count=result.event_count,
        transfer_id=payload.events[0]["transfer_id"],
        head_hash=result.head_hash,
        clock_sources=list(dict.fromkeys(event["clock_source"] for event in payload.events)),
        error=None,
    )


# =============================================================================
# PostgreSQL -> Response Converters
# =============================================================================


async def _pg_event_to_entry(event: Any) -> AuditEntry:
    """Convert a PostgreSQL AuditEvent model to the router AuditEntry schema."""
    actor = await resolve_actor(event.actor_id, event.actor_email)
    return AuditEntry(
        id=event.id,
        timestamp=event.created_at,
        tenant_id=event.tenant_id,
        user_id=event.actor_id,
        user_email=event.actor_email or actor.user_email,
        user_display_name=actor.user_display_name,
        user_resolved=actor.resolved,
        action=event.action,
        resource_type=event.resource_type,
        resource_id=event.resource_id,
        status=event.outcome,
        client_ip=event.client_ip,
        user_agent=event.user_agent,
        details=event.details,
        request_id=event.correlation_id,
        is_synthetic=_is_synthetic_details(event.details),
    )


def _pg_event_to_dict(event: Any) -> dict[str, Any]:
    """Convert a PostgreSQL AuditEvent model to a flat dict for export."""
    return {
        "id": event.id,
        "timestamp": event.created_at.isoformat() if event.created_at else None,
        "tenant_id": event.tenant_id,
        "user_id": event.actor_id,
        "user_email": event.actor_email,
        "action": event.action,
        "resource_type": event.resource_type,
        "resource_id": event.resource_id,
        "status": event.outcome,
        "client_ip": event.client_ip,
        "request_id": event.correlation_id,
        "method": event.method,
        "path": event.path,
        "status_code": event.status_code,
        "duration_ms": event.duration_ms,
        "is_synthetic": _is_synthetic_details(event.details),
    }


# =============================================================================
# OpenSearch Query Helpers
# =============================================================================


def _opensearch_audit_must(
    tenant_id: str,
    *,
    action: str | None = None,
    status: str | None = None,
    resource_type: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    search: str | None = None,
) -> list[dict[str, Any]]:
    must: list[dict[str, Any]] = [{"term": {"tenant_id.keyword": tenant_id}}]
    if action:
        must.append({"term": {"action.keyword": action}})
    if status:
        must.append({"term": {"outcome.keyword": status}})
    if resource_type:
        must.append({"term": {"resource.type.keyword": resource_type}})
    if start_date or end_date:
        ts_range: dict[str, str] = {}
        if start_date:
            ts_range["gte"] = start_date.isoformat()
        if end_date:
            ts_range["lte"] = end_date.isoformat()
        must.append({"range": {"@timestamp": ts_range}})
    if search:
        must.append(
            {
                "multi_match": {
                    "query": search,
                    "fields": [
                        "path",
                        "action",
                        "resource.type",
                        "resource.id",
                        "actor.email",
                        "correlation_id",
                    ],
                }
            }
        )
    return must


async def _query_opensearch_audit(
    client: Any,
    tenant_id: str,
    page: int,
    page_size: int,
    *,
    action: str | None = None,
    status: str | None = None,
    resource_type: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    search: str | None = None,
) -> AuditListResponse | None:
    """Query audit* index in OpenSearch."""
    must = _opensearch_audit_must(
        tenant_id,
        action=action,
        status=status,
        resource_type=resource_type,
        start_date=start_date,
        end_date=end_date,
        search=search,
    )

    body = {
        "query": {"bool": {"must": must}},
        "sort": [{"@timestamp": "desc"}],
        "from": (page - 1) * page_size,
        "size": page_size,
    }

    resp = await client.search(index="audit*", body=body)
    hits = resp.get("hits", {})
    total = hits.get("total", {}).get("value", 0)

    entries = []
    for hit in hits.get("hits", []):
        src = hit["_source"]
        actor_src = src.get("actor", {})
        actor = await resolve_actor(actor_src.get("id"), actor_src.get("email"))
        entries.append(
            AuditEntry(
                id=src.get("event_id", hit["_id"]),
                timestamp=src.get("@timestamp", datetime.now(UTC).isoformat()),
                tenant_id=src.get("tenant_id") or actor_src.get("tenant_id", tenant_id),
                user_id=actor_src.get("id"),
                user_email=actor_src.get("email") or actor.user_email,
                user_display_name=actor.user_display_name,
                user_resolved=actor.resolved,
                action=src.get("action", "unknown"),
                resource_type=src.get("resource", {}).get("type", "unknown"),
                resource_id=src.get("resource", {}).get("id"),
                status=src.get("outcome", "unknown"),
                client_ip=actor_src.get("ip_address"),
                user_agent=actor_src.get("user_agent"),
                details=src.get("details"),
                request_id=src.get("correlation_id"),
                is_synthetic=_is_synthetic_details(src.get("details")),
            )
        )

    return AuditListResponse(
        entries=entries,
        total=total,
        page=page,
        page_size=page_size,
        has_more=(page * page_size) < total,
    )


async def _query_opensearch_audit_stats(
    client: Any,
    tenant_id: str,
    *,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    action: str | None = None,
    status: str | None = None,
    resource_type: str | None = None,
    search: str | None = None,
) -> AuditStatsResponse | None:
    """Query audit aggregates from OpenSearch."""
    window_start, window_end = _stats_window(start_date=start_date, end_date=end_date)
    must = _opensearch_audit_must(
        tenant_id,
        action=action,
        status=status,
        resource_type=resource_type,
        start_date=window_start,
        end_date=window_end,
        search=search,
    )

    body = {
        "query": {"bool": {"must": must}},
        "size": 0,
        "aggs": {
            "by_action": {"terms": {"field": "action.keyword", "size": 20, "order": {"_count": "desc"}}},
            "by_status": {"terms": {"field": "outcome.keyword", "size": 20, "order": {"_count": "desc"}}},
            "unique_actors": {"cardinality": {"field": "actor.id.keyword"}},
            "success_count": {"filter": {"term": {"outcome.keyword": "success"}}},
        },
    }
    resp = await client.search(index="audit*", body=body)
    hits = resp.get("hits", {})
    total_events = int(hits.get("total", {}).get("value", 0) or 0)
    aggs = resp.get("aggregations", {})
    by_action = {bucket["key"]: int(bucket["doc_count"]) for bucket in aggs.get("by_action", {}).get("buckets", [])}
    by_status = {bucket["key"]: int(bucket["doc_count"]) for bucket in aggs.get("by_status", {}).get("buckets", [])}
    success_count = int(aggs.get("success_count", {}).get("doc_count", 0) or 0)

    return AuditStatsResponse(
        total_events=total_events,
        success_count=success_count,
        failed_count=total_events - success_count,
        unique_actors=int(aggs.get("unique_actors", {}).get("value", 0) or 0),
        by_action=by_action,
        by_status=by_status,
        window_start=window_start,
        window_end=window_end,
    )


async def _query_opensearch_audit_actions(client: Any, tenant_id: str) -> AuditActionsResponse | None:
    """Query top distinct audit actions from OpenSearch over the last 30 days."""
    window_start, window_end = _stats_window()
    must = _opensearch_audit_must(tenant_id, start_date=window_start, end_date=window_end)
    body = {
        "query": {"bool": {"must": must}},
        "size": 0,
        "aggs": {
            "actions": {"terms": {"field": "action.keyword", "size": 100, "order": {"_count": "desc"}}},
        },
    }
    resp = await client.search(index="audit*", body=body)
    buckets = resp.get("aggregations", {}).get("actions", {}).get("buckets", [])
    return AuditActionsResponse(
        actions=[AuditActionCount(action=bucket["key"], count=int(bucket["doc_count"])) for bucket in buckets],
        window_start=window_start,
        window_end=window_end,
    )


async def _query_opensearch_security(
    client: Any,
    tenant_id: str,
    limit: int,
    *,
    severity: str | None = None,
    event_type: str | None = None,
) -> SecurityEventsResponse | None:
    """Query audit-* for security events (severity >= warning). Returns None if empty."""
    # Use .keyword suffix — audit index fields are text type
    must: list[dict[str, Any]] = [
        {"term": {"tenant_id.keyword": tenant_id}},
        {"terms": {"severity.keyword": ["warning", "error", "critical"]}},
    ]
    if severity:
        must[-1] = {"term": {"severity.keyword": severity}}
    if event_type:
        must.append({"match": {"event_type": event_type}})

    body = {
        "query": {"bool": {"must": must}},
        "sort": [{"@timestamp": "desc"}],
        "size": limit,
    }

    resp = await client.search(index="audit*", body=body)
    hits = resp.get("hits", {})
    total = hits.get("total", {}).get("value", 0)
    if total == 0:
        return None

    events = []
    summary: dict[str, int] = {}
    for hit in hits.get("hits", []):
        src = hit["_source"]
        et = src.get("event_type", "unknown")
        summary[et] = summary.get(et, 0) + 1
        events.append(
            SecurityEvent(
                id=src.get("event_id", hit["_id"]),
                timestamp=src.get("@timestamp", datetime.now(UTC).isoformat()),
                tenant_id=src.get("actor", {}).get("tenant_id", tenant_id),
                event_type=et,
                severity=src.get("severity", "info"),
                user_id=src.get("actor", {}).get("id"),
                client_ip=src.get("actor", {}).get("ip_address"),
                description=src.get("action", ""),
                details=src.get("details"),
            )
        )

    return SecurityEventsResponse(
        events=events,
        total=total,
        summary=summary,
    )
