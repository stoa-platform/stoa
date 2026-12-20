# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from src.auth import User
from src.routers import apis
from src.services.gitops_writer import CreateApiResult, GitOpsRaceExhaustedError, LegacyCollisionError

TENANT_ID = "acme"
API_ID = "orders"


@pytest.fixture
def api_create() -> apis.APICreate:
    return apis.APICreate(name=API_ID, display_name="Orders", backend_url="https://orders.example.com")


@pytest.fixture
def gitops_dependencies() -> Iterator[tuple[MagicMock, MagicMock]]:
    with (
        patch.object(apis, "_build_catalog_git_client", autospec=True),
        patch.object(apis, "GitOpsWriter", autospec=True) as writer,
        patch.object(apis, "CatalogRepository", autospec=True) as catalog,
    ):
        yield writer.return_value, catalog.return_value


@pytest.mark.parametrize(
    ("writer_error", "expected_status"),
    [
        pytest.param(
            LegacyCollisionError(tenant_id=TENANT_ID, api_id=API_ID, category="D"), 409, id="legacy-collision"
        ),
        pytest.param(
            GitOpsRaceExhaustedError(tenant_id=TENANT_ID, api_id=API_ID, attempts=3), 503, id="race-exhausted"
        ),
    ],
)
async def test_regression_cab_2896_writer_error_does_not_commit(
    api_create: apis.APICreate,
    gitops_dependencies: tuple[MagicMock, MagicMock],
    mock_user_tenant_admin: User,
    mock_db_session: AsyncMock,
    writer_error: Exception,
    expected_status: int,
) -> None:
    writer, _ = gitops_dependencies
    writer.create_api.side_effect = writer_error

    with pytest.raises(HTTPException) as exc:
        await apis._create_api_gitops(
            tenant_id=TENANT_ID, api=api_create, user=mock_user_tenant_admin, db=mock_db_session
        )

    assert exc.value.status_code == expected_status
    writer.create_api.assert_awaited_once()
    mock_db_session.commit.assert_not_awaited()


async def test_regression_cab_2896_missing_projection_returns_500_after_commit(
    api_create: apis.APICreate,
    gitops_dependencies: tuple[MagicMock, MagicMock],
    mock_user_tenant_admin: User,
    mock_db_session: AsyncMock,
) -> None:
    writer, catalog = gitops_dependencies
    writer.create_api.return_value = CreateApiResult(
        api_id=API_ID,
        api_name=API_ID,
        git_path=f"tenants/{TENANT_ID}/apis/{API_ID}/api.yaml",
        git_commit_sha="a" * 40,
        catalog_content_hash="b" * 64,
        case="A",
    )

    def read_missing_projection(_tenant_id: str, _api_id: str) -> None:
        mock_db_session.commit.assert_awaited_once()
        return None

    catalog.get_api_by_id.side_effect = read_missing_projection

    with pytest.raises(HTTPException) as exc:
        await apis._create_api_gitops(
            tenant_id=TENANT_ID, api=api_create, user=mock_user_tenant_admin, db=mock_db_session
        )

    assert exc.value.status_code == 500
    assert exc.value.detail == "internal error: api_catalog projection missing"
    writer.create_api.assert_awaited_once()
    mock_db_session.commit.assert_awaited_once()
    catalog.get_api_by_id.assert_awaited_once_with(TENANT_ID, API_ID)
