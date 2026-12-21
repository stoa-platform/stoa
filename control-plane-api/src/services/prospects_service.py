"""Prospects service for admin dashboard (CAB-911).

Provides business logic for querying prospect data across the invites,
prospect_events, and prospect_feedback tables.
"""

import csv
import io
import logging
import re
from datetime import datetime
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import DateTime, Uuid, and_, case, cast, false, func, literal, null, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Bundle, aliased

from ..models.invite import Invite, InviteStatus
from ..models.prospect_event import EventType, ProspectEvent
from ..models.prospect_feedback import ProspectFeedback
from ..models.tenant import Tenant
from ..schemas.prospects import (
    CompanyStats,
    ConversionFunnel,
    NPSCategory,
    NPSDistribution,
    ProspectDetail,
    ProspectEventDetail,
    ProspectListMeta,
    ProspectListResponse,
    ProspectMetrics,
    ProspectsMetricsResponse,
    ProspectSummary,
    TimingMetrics,
)

logger = logging.getLogger(__name__)

# Timeline event limit (prevent loading huge event histories)
TIMELINE_LIMIT = 50


async def _landing_relation(db: AsyncSession, model: Any) -> Any:
    table = model.__table__
    if await db.scalar(select(func.to_regclass(table.fullname))) is not None:
        return model
    empty = select(*(cast(null(), col.type).label(col.name) for col in table.c)).where(false()).subquery()
    return aliased(model, empty, adapt_on_names=True)


async def _projection(db: AsyncSession) -> tuple[Any, Any, Any]:
    """Build the same read-only relation for detail, paging, export and aggregates.

    Probe optional landing tables without issuing a failing statement in the
    caller's transaction. Permissions and other SQL errors still propagate.
    """
    invitation = await _landing_relation(db, Invite)
    events = await _landing_relation(db, ProspectEvent)
    feedback = await _landing_relation(db, ProspectFeedback)
    settings = Tenant.settings
    owner = settings["owner_email"].as_string()
    demo = settings["demo_prospect"]
    signup = select(
        Tenant.uuid.label("id"),
        Tenant.id.label("tenant_id"),
        owner.label("email"),
        func.coalesce(func.nullif(Tenant.description, ""), Tenant.name).label("company"),
        literal("self_service").label("source"),
        Tenant.created_at,
        Tenant.provisioning_status,
        Tenant.provisioning_started_at,
    ).where(settings["signup_origin"].as_string() == "self_service", owner != "")
    synthetic = select(
        cast(demo["id"].as_string(), Uuid),
        Tenant.id,
        demo["email"].as_string(),
        demo["company"].as_string(),
        literal("demo_seed"),
        cast(demo["created_at"].as_string(), DateTime(timezone=True)),
        null(),
        null(),
    ).where(
        Tenant.id == "demo-client",
        demo["source"].as_string() == "demo_seed",
        demo["email"].as_string() == "prospect-demo@gostoa.local",
    )
    tenants = signup.union_all(synthetic).cte("tenant_prospects")
    tenant = tenants.c
    # Prefer the latest matching invitation. Retain its identity for feedback
    # and activity while exposing the stable tenant UUID to Console.
    key = func.coalesce(tenant.id, invitation.id)
    rows = (
        select(
            key.label("id"),
            invitation.id.label("invite_id"),
            func.coalesce(tenant.email, invitation.email).label("email"),
            func.coalesce(tenant.company, invitation.company).label("company"),
            func.coalesce(tenant.source, invitation.source).label("source"),
            func.coalesce(tenant.created_at, invitation.created_at).label("created_at"),
            case(
                (tenant.id.is_(None), invitation.status),
                (tenant.provisioning_status == "ready", "converted"),
                else_="pending",
            ).label("status"),
            invitation.opened_at,
            invitation.expires_at,
            tenant.provisioning_started_at,
            tenant.provisioning_status,
            tenant.source.label("origin"),
        )
        .select_from(
            tenants.join(
                invitation,
                and_(
                    tenant.tenant_id == invitation.tenant_id, func.lower(tenant.email) == func.lower(invitation.email)
                ),
                full=True,
            )
        )
        .distinct(key)
        .order_by(key, invitation.created_at.desc(), invitation.id)
        .cte("prospects")
    )
    return rows.c, events, feedback


async def list_prospects(
    db: AsyncSession,
    company: str | None = None,
    status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    page: int = 1,
    limit: int = 25,
) -> ProspectListResponse:
    """List prospects with filters and pagination.

    Args:
        db: Database session
        company: Filter by company name (partial match, case-insensitive)
        status: Filter by status (pending, opened, converted, expired)
        date_from: Filter invites created after this date
        date_to: Filter invites created before this date
        page: Page number (1-indexed)
        limit: Items per page

    Returns:
        ProspectListResponse with data and pagination metadata
    """
    prospect, event_table, feedback_table = await _projection(db)
    # Subquery for last activity timestamp
    last_activity_subq = (
        select(
            event_table.invite_id,
            func.max(event_table.timestamp).label("last_activity"),
        )
        .group_by(event_table.invite_id)
        .subquery()
    )

    # Subquery for first tool_called event timestamp
    first_tool_subq = (
        select(
            event_table.invite_id,
            func.min(event_table.timestamp).label("first_tool_at"),
        )
        .where(event_table.event_type == EventType.TOOL_CALLED.value)
        .group_by(event_table.invite_id)
        .subquery()
    )

    # Subquery for event count
    event_count_subq = (
        select(
            event_table.invite_id,
            func.count(event_table.id).label("event_count"),
        )
        .group_by(event_table.invite_id)
        .subquery()
    )

    # Main query with joins
    query = (
        select(
            Bundle("prospect", *prospect),
            feedback_table.nps_score,
            feedback_table.comment,
            last_activity_subq.c.last_activity,
            first_tool_subq.c.first_tool_at,
            event_count_subq.c.event_count,
        )
        .outerjoin(feedback_table, prospect.invite_id == feedback_table.invite_id)
        .outerjoin(last_activity_subq, prospect.invite_id == last_activity_subq.c.invite_id)
        .outerjoin(first_tool_subq, prospect.invite_id == first_tool_subq.c.invite_id)
        .outerjoin(event_count_subq, prospect.invite_id == event_count_subq.c.invite_id)
    )

    # Apply filters
    if company:
        query = query.where(prospect.company.ilike(f"%{company}%"))
    if status:
        query = query.where(prospect.status == status)
    if date_from:
        query = query.where(prospect.created_at >= date_from)
    if date_to:
        query = query.where(prospect.created_at <= date_to)

    # Count total before pagination
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar_one()

    # Apply pagination and ordering
    query = query.order_by(prospect.created_at.desc(), prospect.id)
    query = query.offset((page - 1) * limit).limit(limit)

    result = await db.execute(query)
    rows = result.all()

    # Transform to response
    prospects = []
    for row in rows:
        invite = row[0]
        nps_score = row[1]
        row[2]
        last_activity = row[3]
        first_tool_at = row[4]
        event_count = row[5] or 0

        # Calculate time to first tool (from opened_at to first_tool_at)
        time_to_first_tool = None
        if invite.opened_at and first_tool_at:
            delta = first_tool_at - invite.opened_at
            time_to_first_tool = delta.total_seconds()

        # Determine NPS category
        nps_category: NPSCategory | None = None
        if nps_score is not None:
            if nps_score >= 9:
                nps_category = "promoter"
            elif nps_score >= 7:
                nps_category = "passive"
            else:
                nps_category = "detractor"

        prospects.append(
            ProspectSummary(
                id=invite.id,
                email=invite.email,
                company=invite.company,
                status=invite.status,
                source=invite.source,
                created_at=invite.created_at,
                opened_at=invite.opened_at,
                last_activity_at=last_activity,
                time_to_first_tool_seconds=time_to_first_tool,
                nps_score=nps_score,
                nps_category=nps_category,
                total_events=event_count,
            )
        )

    return ProspectListResponse(
        data=prospects,
        meta=ProspectListMeta(total=total, page=page, limit=limit),
    )


async def get_prospect_detail(
    db: AsyncSession,
    invite_id: UUID,
) -> ProspectDetail | None:
    """Get detailed prospect info with timeline.

    Args:
        db: Database session
        invite_id: UUID of the invite

    Returns:
        ProspectDetail with metrics and timeline, or None if not found
    """
    prospect, event_table, feedback_table = await _projection(db)
    # Get invite with feedback
    query = (
        select(Bundle("prospect", *prospect), feedback_table)
        .outerjoin(feedback_table, prospect.invite_id == feedback_table.invite_id)
        .where((prospect.id == invite_id) | (prospect.invite_id == invite_id))
    )
    result = await db.execute(query)
    row = result.first()

    if not row:
        return None

    invite, feedback = row

    # Get events (limited to TIMELINE_LIMIT, most recent first)
    events_query = (
        select(event_table)
        .where(event_table.invite_id == getattr(invite, "invite_id", invite.id))
        .order_by(event_table.timestamp.desc())
        .limit(TIMELINE_LIMIT)
    )
    events_result = await db.execute(events_query)
    events = list(events_result.scalars().all())

    # Calculate metrics
    metrics = await _calculate_metrics(db, invite, events)

    # Find first tool call for marking in timeline
    first_tool_call_id = None
    for event in reversed(events):  # Oldest first to find the first
        if event.event_type == EventType.TOOL_CALLED.value:
            first_tool_call_id = event.id
            break

    # Transform events to timeline (errors separated)
    timeline = []
    errors = []
    for event in events:
        event_detail = ProspectEventDetail(
            id=event.id,
            event_type=event.event_type,
            timestamp=event.timestamp,
            metadata=event.event_data,
            is_first_tool_call=event.id == first_tool_call_id,
        )
        if event.event_type == EventType.ERROR_ENCOUNTERED.value:
            errors.append(event_detail)
        timeline.append(event_detail)

    if getattr(invite, "origin", None) in ("self_service", "demo_seed"):
        timeline.append(
            ProspectEventDetail(
                is_first_tool_call=False,
                id=uuid5(invite.id, "created"),
                event_type=f"{invite.origin}_created",
                timestamp=invite.created_at,
                metadata=(
                    {"status": invite.provisioning_status}
                    if invite.provisioning_status and not invite.provisioning_started_at
                    else {}
                ),
            )
        )
        if invite.provisioning_started_at:
            timeline.append(
                ProspectEventDetail(
                    is_first_tool_call=False,
                    id=uuid5(invite.id, "provisioning"),
                    event_type="provisioning_started",
                    timestamp=invite.provisioning_started_at,
                    metadata={"status": invite.provisioning_status},
                )
            )
        timeline.sort(key=lambda item: item.timestamp, reverse=True)

    # Determine NPS category
    nps_category: NPSCategory | None = None
    if feedback and feedback.nps_score is not None:
        if feedback.nps_score >= 9:
            nps_category = "promoter"
        elif feedback.nps_score >= 7:
            nps_category = "passive"
        else:
            nps_category = "detractor"

    return ProspectDetail(
        id=invite.id,
        email=invite.email,
        company=invite.company,
        status=invite.status,
        source=invite.source,
        created_at=invite.created_at,
        opened_at=invite.opened_at,
        expires_at=invite.expires_at,
        nps_score=feedback.nps_score if feedback else None,
        nps_category=nps_category,
        nps_comment=feedback.comment if feedback else None,
        metrics=metrics,
        timeline=timeline,
        errors=errors,
    )


async def _calculate_metrics(
    db: AsyncSession,
    invite: Invite,
    events: list[ProspectEvent],
) -> ProspectMetrics:
    """Calculate metrics for a prospect."""
    # Group events by type
    tools_called = 0
    pages_viewed = 0
    errors_count = 0
    first_tool_at = None
    last_event_at = None
    first_event_at = None

    for event in events:
        if event.event_type == EventType.TOOL_CALLED.value:
            tools_called += 1
            if first_tool_at is None or event.timestamp < first_tool_at:
                first_tool_at = event.timestamp
        elif event.event_type == EventType.PAGE_VIEWED.value:
            pages_viewed += 1
        elif event.event_type == EventType.ERROR_ENCOUNTERED.value:
            errors_count += 1

        if last_event_at is None or event.timestamp > last_event_at:
            last_event_at = event.timestamp
        if first_event_at is None or event.timestamp < first_event_at:
            first_event_at = event.timestamp

    # Calculate time metrics
    time_to_open = None
    if invite.opened_at:
        delta = invite.opened_at - invite.created_at
        time_to_open = delta.total_seconds()

    time_to_first_tool = None
    if invite.opened_at and first_tool_at:
        delta = first_tool_at - invite.opened_at
        time_to_first_tool = delta.total_seconds()

    session_duration = None
    if first_event_at and last_event_at:
        delta = last_event_at - first_event_at
        session_duration = delta.total_seconds()

    return ProspectMetrics(
        time_to_open_seconds=time_to_open,
        time_to_first_tool_seconds=time_to_first_tool,
        tools_called_count=tools_called,
        pages_viewed_count=pages_viewed,
        errors_count=errors_count,
        session_duration_seconds=session_duration,
    )


async def get_metrics(
    db: AsyncSession,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> ProspectsMetricsResponse:
    """Calculate aggregated KPIs for the dashboard.

    Args:
        db: Database session
        date_from: Filter invites created after this date
        date_to: Filter invites created before this date

    Returns:
        ProspectsMetricsResponse with aggregated metrics
    """
    prospect, event_table, feedback_table = await _projection(db)
    # Base filter for invites
    base_filter = []
    if date_from:
        base_filter.append(prospect.created_at >= date_from)
    if date_to:
        base_filter.append(prospect.created_at <= date_to)

    # Funnel counts by status
    funnel_query = select(
        func.count(prospect.id).label("total"),
        func.sum(case((prospect.status == InviteStatus.PENDING.value, 1), else_=0)).label("pending"),
        func.sum(case((prospect.status == InviteStatus.OPENED.value, 1), else_=0)).label("opened"),
        func.sum(case((prospect.status == InviteStatus.CONVERTED.value, 1), else_=0)).label("converted"),
        func.sum(case((prospect.status == InviteStatus.EXPIRED.value, 1), else_=0)).label("expired"),
    )
    if base_filter:
        funnel_query = funnel_query.where(*base_filter)

    funnel_result = await db.execute(funnel_query)
    funnel_row = funnel_result.first()

    total_invites = funnel_row.total or 0
    pending = funnel_row.pending or 0
    opened = funnel_row.opened or 0
    converted = funnel_row.converted or 0
    expired = funnel_row.expired or 0

    # NPS distribution
    nps_query = select(
        func.count(feedback_table.id).label("total_feedback"),
        func.sum(case((feedback_table.nps_score >= 9, 1), else_=0)).label("promoters"),
        func.sum(
            case(
                (
                    (feedback_table.nps_score >= 7) & (feedback_table.nps_score < 9),
                    1,
                ),
                else_=0,
            )
        ).label("passives"),
        func.sum(case((feedback_table.nps_score < 7, 1), else_=0)).label("detractors"),
        func.avg(feedback_table.nps_score).label("avg_score"),
    )
    nps_query = nps_query.join(prospect.id.table, feedback_table.invite_id == prospect.invite_id)
    if base_filter:
        nps_query = nps_query.where(*base_filter)

    nps_result = await db.execute(nps_query)
    nps_row = nps_result.first()
    if nps_row is None:
        raise RuntimeError("Missing NPS aggregate")

    total_feedback = nps_row.total_feedback or 0
    promoters = nps_row.promoters or 0
    passives = nps_row.passives or 0
    detractors = nps_row.detractors or 0
    avg_score = float(nps_row.avg_score) if nps_row.avg_score else None

    # Calculate NPS score: ((promoters - detractors) / total) * 100
    nps_score = 0.0
    if total_feedback > 0:
        nps_score = ((promoters - detractors) / total_feedback) * 100

    no_response = total_invites - total_feedback

    # Timing metrics - average time to first tool
    # Subquery to get first tool call time per invite
    first_tool_subq = (
        select(
            event_table.invite_id,
            func.min(event_table.timestamp).label("first_tool_at"),
        )
        .where(event_table.event_type == EventType.TOOL_CALLED.value)
        .group_by(event_table.invite_id)
        .subquery()
    )

    timing_query = select(
        func.avg(
            func.extract(
                "epoch",
                first_tool_subq.c.first_tool_at - prospect.opened_at,
            )
        ).label("avg_time_to_tool"),
        func.avg(
            func.extract(
                "epoch",
                prospect.opened_at - prospect.created_at,
            )
        ).label("avg_time_to_open"),
    ).outerjoin(first_tool_subq, prospect.invite_id == first_tool_subq.c.invite_id)

    if base_filter:
        timing_query = timing_query.where(*base_filter)
    # Only include invites that have been opened
    timing_query = timing_query.where(prospect.opened_at.isnot(None))

    timing_result = await db.execute(timing_query)
    timing_row = timing_result.first()

    avg_time_to_tool = (
        float(timing_row.avg_time_to_tool)
        if timing_row is not None and timing_row.avg_time_to_tool is not None
        else None
    )
    avg_time_to_open = (
        float(timing_row.avg_time_to_open)
        if timing_row is not None and timing_row.avg_time_to_open is not None
        else None
    )

    # Top companies
    companies_query = (
        select(
            prospect.company,
            func.count(prospect.id).label("invite_count"),
            func.sum(case((prospect.status == InviteStatus.CONVERTED.value, 1), else_=0)).label("converted_count"),
        )
        .group_by(prospect.company)
        .order_by(func.count(prospect.id).desc())
        .limit(5)
    )
    if base_filter:
        companies_query = companies_query.where(*base_filter)

    companies_result = await db.execute(companies_query)
    top_companies = [
        CompanyStats(
            company=row.company,
            invite_count=row.invite_count,
            converted_count=row.converted_count or 0,
        )
        for row in companies_result.all()
    ]

    return ProspectsMetricsResponse(
        total_invited=total_invites,
        total_active=opened + converted,
        avg_time_to_tool=avg_time_to_tool,
        avg_nps=avg_score,
        by_status=ConversionFunnel(
            total_invites=total_invites,
            pending=pending,
            opened=opened,
            converted=converted,
            expired=expired,
        ),
        nps=NPSDistribution(
            promoters=promoters,
            passives=passives,
            detractors=detractors,
            no_response=no_response,
            nps_score=nps_score,
            avg_score=avg_score,
        ),
        timing=TimingMetrics(
            avg_time_to_open_seconds=avg_time_to_open,
            avg_time_to_first_tool_seconds=avg_time_to_tool,
        ),
        top_companies=top_companies,
    )


# Include full-width operators recognized by some spreadsheet locales.
_CSV_FORMULA_PREFIX = re.compile(r"\s*[=+@\t\r\n\uff1d\uff0b\uff0d\uff20-]")


def _sanitize_csv_cell(value: str | None) -> str:
    """Force formula-like text to stay literal without trimming the original cell."""
    if not value:
        return ""
    return "'" + value if _CSV_FORMULA_PREFIX.match(value) else value


async def export_prospects_csv(
    db: AsyncSession,
    company: str | None = None,
    status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> str:
    """Export prospects to CSV format.

    Args:
        db: Database session
        company: Filter by company name
        status: Filter by status
        date_from: Filter by start date
        date_to: Filter by end date

    Returns:
        CSV content as string
    """
    prospect, event_table, feedback_table = await _projection(db)
    # Subquery for first tool_called event timestamp
    first_tool_subq = (
        select(
            event_table.invite_id,
            func.min(event_table.timestamp).label("first_tool_at"),
        )
        .where(event_table.event_type == EventType.TOOL_CALLED.value)
        .group_by(event_table.invite_id)
        .subquery()
    )

    # Main query
    query = (
        select(
            Bundle("prospect", *prospect),
            feedback_table.nps_score,
            feedback_table.comment,
            first_tool_subq.c.first_tool_at,
        )
        .outerjoin(feedback_table, prospect.invite_id == feedback_table.invite_id)
        .outerjoin(first_tool_subq, prospect.invite_id == first_tool_subq.c.invite_id)
    )

    # Apply filters
    if company:
        query = query.where(prospect.company.ilike(f"%{company}%"))
    if status:
        query = query.where(prospect.status == status)
    if date_from:
        query = query.where(prospect.created_at >= date_from)
    if date_to:
        query = query.where(prospect.created_at <= date_to)

    query = query.order_by(prospect.created_at.desc(), prospect.id)

    result = await db.execute(query)
    rows = result.all()

    # Build CSV
    output = io.StringIO()
    writer = csv.writer(output)

    # Header
    writer.writerow(
        [
            "ID",
            "Email",
            "Company",
            "Status",
            "Source",
            "Created At",
            "Opened At",
            "Time to First Tool (seconds)",
            "NPS Score",
            "NPS Comment",
        ]
    )

    # Data rows
    for row in rows:
        invite = row[0]
        nps_score = row[1]
        nps_comment = row[2]
        first_tool_at = row[3]

        # Calculate time to first tool
        time_to_tool = ""
        if invite.opened_at and first_tool_at:
            delta = first_tool_at - invite.opened_at
            time_to_tool = str(int(delta.total_seconds()))

        writer.writerow(
            [
                str(invite.id),
                _sanitize_csv_cell(invite.email),
                _sanitize_csv_cell(invite.company),
                _sanitize_csv_cell(invite.status),
                _sanitize_csv_cell(invite.source),
                invite.created_at.isoformat(),
                invite.opened_at.isoformat() if invite.opened_at else "",
                time_to_tool,
                str(nps_score) if nps_score else "",
                _sanitize_csv_cell(nps_comment),
            ]
        )

    return output.getvalue()
