# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression coverage for expired welcome links (CAB-3193)."""

import json
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane import database
from control_plane.api.v1.welcome import welcome
from control_plane.models.invite import Invite, InviteStatus


@pytest.mark.parametrize(
    ("initial", "expected"),
    [
        (InviteStatus.PENDING, InviteStatus.EXPIRED),
        (InviteStatus.OPENED, InviteStatus.EXPIRED),
        (InviteStatus.CONVERTED, InviteStatus.CONVERTED),
        (InviteStatus.EXPIRED, InviteStatus.EXPIRED),
    ],
)
async def test_regression_cab_3193_welcome_expired(monkeypatch, initial, expected):
    now = datetime.now(UTC)
    opened_at = now - timedelta(days=2) if initial == InviteStatus.OPENED else None
    invite = Invite(status=initial.value, expires_at=now - timedelta(days=1), opened_at=opened_at)
    mark_converted = Mock(wraps=invite.mark_converted)
    monkeypatch.setattr(invite, "mark_converted", mark_converted)

    session = MagicMock(spec=AsyncSession)
    session.execute.return_value = Mock(scalar_one_or_none=lambda: invite)
    monkeypatch.setattr(database, "async_session_maker", lambda: nullcontext(session))

    async with asynccontextmanager(database.get_db)() as db:
        response = await welcome("expired-link", db)

    assert response.status_code == 410
    assert json.loads(response.body) == {
        "detail": {"code": "invite_expired", "message": "This invite link has expired"}
    }
    assert invite.status == expected.value
    assert invite.opened_at == opened_at
    mark_converted.assert_not_called()
    session.add.assert_not_called()
    if initial != expected:
        session.flush.assert_awaited_once()
        session.refresh.assert_awaited_once_with(invite)
    else:
        session.flush.assert_not_awaited()
        session.refresh.assert_not_awaited()
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()
