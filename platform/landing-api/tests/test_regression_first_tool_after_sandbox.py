"""Regression tests for time to first tool after sandbox creation."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.models.prospect_event import EventType, ProspectEvent


async def _get_metrics(
    client: AsyncClient,
    db_session: AsyncSession,
    events: list[tuple[EventType, int]],
) -> dict:
    created = await client.post(
        "/api/v1/invites",
        json={"email": "test@example.com", "company": "Test"},
    )
    assert created.status_code == 201
    invite_id = UUID(created.json()["id"])
    start = datetime.now(UTC)
    for event_type, seconds in events:
        db_session.add(
            ProspectEvent(
                invite_id=invite_id,
                event_type=event_type.value,
                timestamp=start + timedelta(seconds=seconds),
            )
        )
    await db_session.flush()

    response = await client.get(f"/api/v1/invites/{invite_id}/metrics")
    assert response.status_code == 200
    return response.json()


async def test_regression_cab_3197_first_tool_after_sandbox(
    client: AsyncClient, db_session: AsyncSession
):
    data = await _get_metrics(
        client,
        db_session,
        [(EventType.TOOL_CALLED, 0), (EventType.SANDBOX_CREATED, 10), (EventType.TOOL_CALLED, 14)],
    )

    assert data["metrics"]["time_to_first_tool_seconds"] == 4.0
    assert data["metrics"]["tools_called_count"] == 2
    assert len(data["timeline"]) == 3


async def test_regression_cab_3197_only_tool_before_sandbox(
    client: AsyncClient, db_session: AsyncSession
):
    data = await _get_metrics(
        client, db_session, [(EventType.TOOL_CALLED, 0), (EventType.SANDBOX_CREATED, 10)]
    )

    assert data["metrics"]["time_to_first_tool_seconds"] is None


async def test_regression_cab_3197_tool_at_sandbox_creation(
    client: AsyncClient, db_session: AsyncSession
):
    data = await _get_metrics(
        client, db_session, [(EventType.TOOL_CALLED, 10), (EventType.SANDBOX_CREATED, 10)]
    )

    assert data["metrics"]["time_to_first_tool_seconds"] == 0.0
