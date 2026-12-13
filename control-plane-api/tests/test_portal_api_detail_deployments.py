# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import create_engine

from src.auth.dependencies import User
from src.models.catalog import APICatalog
from src.repositories.catalog import CatalogRepository
from src.routers.portal import get_portal_api


@pytest.mark.parametrize(
    ("deployments", "metadata", "expected"),
    [
        pytest.param([("dev", "synced")], {}, {"dev": True}, id="synced-dev"),
        pytest.param(
            [("dev", "drifted"), ("dev", "drifted"), ("staging", "pending")],
            {},
            {"dev": True, "staging": True},
            id="multiple-gateways",
        ),
        pytest.param([("dev", "error"), ("staging", "deleting")], {}, {}, id="failed-or-removing"),
        pytest.param([], {"deployments": {"production": True}}, {}, id="stale-metadata"),
    ],
)
async def test_regression_portal_api_detail_deployments(
    mock_db_session: AsyncMock,
    mock_user_tenant_admin: User,
    deployments: list[tuple[str, str]],
    metadata: dict,
    expected: dict[str, bool],
) -> None:
    api = APICatalog(id=uuid4(), api_id="orders", tenant_id="acme", portal_published=True, api_metadata=metadata)

    # Execute the real join and status filter on just the columns used by the portal.
    with create_engine("sqlite://").connect() as conn:
        conn.exec_driver_sql("CREATE TABLE gateway_instances (id TEXT, environment TEXT)")
        conn.exec_driver_sql(
            "CREATE TABLE gateway_deployments (api_catalog_id TEXT, gateway_instance_id TEXT, sync_status TEXT)"
        )
        other_gateway = uuid4().hex
        conn.exec_driver_sql("INSERT INTO gateway_instances VALUES (?, 'production')", (other_gateway,))
        conn.exec_driver_sql("INSERT INTO gateway_deployments VALUES (?, ?, 'synced')", (uuid4().hex, other_gateway))
        for env, status in deployments:
            gateway_id = uuid4().hex
            conn.exec_driver_sql("INSERT INTO gateway_instances VALUES (?, ?)", (gateway_id, env))
            conn.exec_driver_sql("INSERT INTO gateway_deployments VALUES (?, ?, ?)", (api.id.hex, gateway_id, status))

        mock_db_session.execute.side_effect = conn.execute
        with patch.object(CatalogRepository, "find_api_by_name", return_value=api):
            result = await get_portal_api(api_id="orders", user=mock_user_tenant_admin, db=mock_db_session)

    assert result.deployments == expected
