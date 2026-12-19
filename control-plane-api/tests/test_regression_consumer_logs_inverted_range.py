# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize("path", ["/v1/logs/calls", "/v1/logs/calls/export"])
@pytest.mark.parametrize(
    ("start_time", "end_time"),
    [
        ("2025-01-01T13:00Z", "2025-01-01T12:00Z"),
        ("2025-01-01T11:00-02:00", "2025-01-01T12:00Z"),
    ],
)
def test_regression_consumer_logs_inverted_range(
    client_as_tenant_admin: TestClient, path: str, start_time: str, end_time: str
) -> None:
    with patch("src.routers.self_service_logs.loki_client", autospec=True) as loki:
        loki.get_recent_calls.return_value = []
        response = client_as_tenant_admin.get(path, params={"start_time": start_time, "end_time": end_time})

    assert response.status_code == 422
    assert response.json()["detail"] == "start_time must be before or equal to end_time"
    loki.get_recent_calls.assert_not_called()
