# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression coverage for the legacy API creation transaction."""

from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import User
from src.routers import apis


@pytest.fixture
def api_create_request() -> apis.APICreate:
    return apis.APICreate(name="weather-api", display_name="Weather API", backend_url="https://api.example.com")


@pytest.fixture
def transaction_mocks(monkeypatch: pytest.MonkeyPatch) -> tuple[AsyncMock, Mock, Mock]:
    # Record operations when awaited, so creating the coroutines in order is insufficient.
    calls = Mock()
    db = AsyncMock(spec=AsyncSession)
    db.execute.side_effect = calls.execute
    db.commit.side_effect = calls.commit
    kafka = Mock(
        emit_api_created=AsyncMock(side_effect=calls.emit_api_created),
        emit_audit_event=AsyncMock(side_effect=calls.emit_audit_event),
    )
    monkeypatch.setattr(apis.TenantRepository, "get_by_id", AsyncMock(return_value=None))
    monkeypatch.setattr(apis, "kafka_service", kafka)
    return db, kafka, calls


@pytest.mark.parametrize("failing_method", ["execute", "commit"], ids=["insert-failure", "commit-failure"])
async def test_regression_cab_2897_legacy_create_rolls_back_without_events(
    failing_method: str,
    api_create_request: apis.APICreate,
    mock_user_tenant_admin: User,
    transaction_mocks: tuple[AsyncMock, Mock, Mock],
) -> None:
    db, kafka, _ = transaction_mocks
    failing_operation = getattr(db, failing_method)
    failing_operation.side_effect = RuntimeError("database operation failed")

    with pytest.raises(HTTPException) as exc_info:
        await apis._create_api_legacy(tenant_id="acme", api=api_create_request, user=mock_user_tenant_admin, db=db)

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == "Failed to create API. Please try again or contact support."
    failing_operation.assert_awaited_once()
    db.rollback.assert_awaited_once_with()
    kafka.emit_api_created.assert_not_called()
    kafka.emit_audit_event.assert_not_called()


async def test_regression_cab_2897_legacy_create_commits_before_events(
    api_create_request: apis.APICreate,
    mock_user_tenant_admin: User,
    transaction_mocks: tuple[AsyncMock, Mock, Mock],
) -> None:
    db, _, calls = transaction_mocks

    result = await apis._create_api_legacy(tenant_id="acme", api=api_create_request, user=mock_user_tenant_admin, db=db)

    assert result.id == api_create_request.name
    assert [record[0] for record in calls.mock_calls] == ["execute", "commit", "emit_api_created", "emit_audit_event"]
    db.rollback.assert_not_awaited()
