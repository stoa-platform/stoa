from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize("route", ["/v1/usage/tokens", "/v1/usage/tokens/compare"])
@pytest.mark.parametrize("sample", ["NaN", "+Inf", "-Inf"])
def test_regression_cab_1977_non_finite_token_counts(
    client_as_tenant_admin: TestClient, route: str, sample: str
) -> None:
    counts = [
        {"metric": {"tool_name": "weather-api"}, "value": [0, sample]},
        {"metric": {"tool_name": "crm-search"}, "value": [0, "800"]},
    ]
    ratios = [
        {"metric": {"tool_name": "weather-api"}, "value": [0, sample]},
        {"metric": {"tool_name": "crm-search"}, "value": [0, "0.2"]},
    ]
    mock_prom = MagicMock(is_enabled=True)
    mock_prom._validate_identifier.return_value = "acme"
    mock_prom._validate_time_range.return_value = "24h"
    mock_prom._query = AsyncMock(side_effect=[counts, ratios])

    with patch("src.routers.usage.PrometheusClient", return_value=mock_prom):
        response = client_as_tenant_admin.get(route)

    assert response.status_code == 200
    data = response.json()
    if route == "/v1/usage/tokens":
        assert data["total_tokens"] == 800
        assert data["by_tool"] == {"weather-api": 0, "crm-search": 800}
    else:
        assert data["total_after"] == 800
        assert data["total_before"] == 1000
        assert data["total_saved"] == 200
        assert data["by_tool"]["weather-api"] == {"before": 0, "after": 0, "saved": 0, "reduction_pct": "0.0%"}
        assert data["by_tool"]["crm-search"]["after"] == 800
