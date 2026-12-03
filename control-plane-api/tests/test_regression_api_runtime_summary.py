# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for API runtime deployment summaries (CAB-2898)."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy.engine import Result
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.gateway_deployment import DeploymentSyncStatus
from src.services.api_runtime_summary import load_api_runtime_deployment_summaries


@pytest.fixture
def session() -> MagicMock:
    session = MagicMock(spec=AsyncSession)
    session.execute.return_value = MagicMock(spec=Result)
    return session


def _row(
    catalog_id: UUID,
    environment: str,
    gateway_name: str,
    status: DeploymentSyncStatus,
    *,
    error: str | None = None,
    last_attempt: datetime | None = None,
    last_success: datetime | None = None,
    updated_at: datetime | None = None,
) -> tuple[SimpleNamespace, SimpleNamespace]:
    deployment = SimpleNamespace(
        api_catalog_id=catalog_id,
        sync_status=status,
        sync_error=error,
        last_sync_attempt=last_attempt,
        last_sync_success=last_success,
        updated_at=updated_at,
    )
    gateway = SimpleNamespace(environment=environment, name=gateway_name)
    return deployment, gateway


async def test_regression_cab_2898_empty_catalog_ids_skip_query(session: MagicMock) -> None:
    assert await load_api_runtime_deployment_summaries(session, []) == {}
    session.execute.assert_not_called()


async def test_regression_cab_2898_query_failure_returns_empty_summary(session: MagicMock) -> None:
    session.execute.side_effect = RuntimeError("query failed")

    assert await load_api_runtime_deployment_summaries(session, [uuid4()]) == {}
    session.execute.assert_awaited_once()


async def test_regression_cab_2898_groups_by_catalog_and_environment(session: MagicMock) -> None:
    first_api, second_api = uuid4(), uuid4()
    session.execute.return_value.all.return_value = [
        _row(first_api, "dev", "dev-a", DeploymentSyncStatus.SYNCED),
        _row(second_api, "dev", "dev-a", DeploymentSyncStatus.DRIFTED, error="configuration drift"),
        _row(
            first_api,
            "dev",
            "dev-b",
            DeploymentSyncStatus.ERROR,
            error="sync failed",
            updated_at=datetime(2026, 1, 2, tzinfo=UTC),
        ),
        _row(first_api, "dev", "dev-c", DeploymentSyncStatus.SYNCED),
        _row(first_api, "dev", "dev-d", DeploymentSyncStatus.DRIFTED, updated_at=datetime(2026, 1, 1, tzinfo=UTC)),
        _row(first_api, "prod", "prod-a", DeploymentSyncStatus.PENDING),
        _row(second_api, "prod", "prod-a", DeploymentSyncStatus.SYNCED),
        _row(first_api, "prod", "prod-b", DeploymentSyncStatus.SYNCING),
    ]

    summaries = await load_api_runtime_deployment_summaries(session, [first_api, second_api])

    assert summaries == {
        first_api: [
            {
                "environment": "dev",
                "status": "error",
                "gateway_count": 4,
                "synced_count": 2,
                "error_count": 1,
                "pending_count": 0,
                "drifted_count": 1,
                "latest_error": "sync failed",
                "last_sync_success": None,
                "gateway_names": ["dev-a", "dev-b", "dev-c", "dev-d"],
            },
            {
                "environment": "prod",
                "status": "syncing",
                "gateway_count": 2,
                "synced_count": 0,
                "error_count": 0,
                "pending_count": 2,
                "drifted_count": 0,
                "latest_error": None,
                "last_sync_success": None,
                "gateway_names": ["prod-a", "prod-b"],
            },
        ],
        second_api: [
            {
                "environment": "dev",
                "status": "drifted",
                "gateway_count": 1,
                "synced_count": 0,
                "error_count": 0,
                "pending_count": 0,
                "drifted_count": 1,
                "latest_error": "configuration drift",
                "last_sync_success": None,
                "gateway_names": ["dev-a"],
            },
            {
                "environment": "prod",
                "status": "synced",
                "gateway_count": 1,
                "synced_count": 1,
                "error_count": 0,
                "pending_count": 0,
                "drifted_count": 0,
                "latest_error": None,
                "last_sync_success": None,
                "gateway_names": ["prod-a"],
            },
        ],
    }


async def test_regression_cab_2898_selects_latest_error_and_success_independently(session: MagicMock) -> None:
    catalog_id = uuid4()
    latest_error_at = datetime(2026, 1, 3, tzinfo=UTC)
    latest_success_at = datetime(2026, 1, 4, tzinfo=UTC)
    session.execute.return_value.all.return_value = [
        _row(
            catalog_id,
            "dev",
            "dev-a",
            DeploymentSyncStatus.ERROR,
            error="previous error",
            last_attempt=datetime(2026, 1, 2, tzinfo=UTC),
            last_success=datetime(2026, 1, 1, tzinfo=UTC),
            updated_at=datetime(2026, 1, 5, tzinfo=UTC),
        ),
        _row(catalog_id, "dev", "dev-b", DeploymentSyncStatus.SYNCED, last_success=latest_success_at),
        _row(
            catalog_id,
            "dev",
            "dev-c",
            DeploymentSyncStatus.DRIFTED,
            error="latest error",
            updated_at=latest_error_at,
        ),
        _row(
            catalog_id,
            "dev",
            "dev-d",
            DeploymentSyncStatus.ERROR,
            error="oldest error",
            last_attempt=datetime(2026, 1, 1, tzinfo=UTC),
            last_success=datetime(2025, 12, 31, tzinfo=UTC),
        ),
    ]

    summaries = await load_api_runtime_deployment_summaries(session, [catalog_id])

    (summary,) = summaries[catalog_id]
    assert summary["latest_error"] == "latest error"
    assert summary["last_sync_success"] == latest_success_at
