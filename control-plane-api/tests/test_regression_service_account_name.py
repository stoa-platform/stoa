# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

KC_SVC_PATH = "src.routers.service_accounts.keycloak_service"


@pytest.mark.parametrize(
    ("name", "expected_name"),
    [
        ("   ", None),
        ("\t\n ", None),
        (" " + "x" * 51 + " ", None),
        ("  my service  ", "my service"),
        (" " + "x" * 50 + " ", "x" * 50),
    ],
)
def test_regression_cab3160_reject_blank_service_account_name(
    client_as_tenant_admin: TestClient, name: str, expected_name: str | None
) -> None:
    with patch(KC_SVC_PATH) as mock_kc:
        mock_kc.create_service_account = AsyncMock(
            return_value={
                "id": "sa-1",
                "client_id": "sa-acme-admin-service",
                "client_secret": "x" * 8,
                "name": expected_name or name,
            }
        )
        response = client_as_tenant_admin.post("/v1/service-accounts", json={"name": name})

    if expected_name is None:
        assert response.status_code == 422
        mock_kc.create_service_account.assert_not_called()
    else:
        assert response.status_code == 201
        mock_kc.create_service_account.assert_awaited_once()
        assert mock_kc.create_service_account.await_args.kwargs["name"] == expected_name
