# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import httpx
import pytest
import respx

from src.config import settings
from src.services.loki_client import LokiClient


async def test_regression_loki_recent_calls_escapes_all_filters(
    monkeypatch: pytest.MonkeyPatch, respx_mock: respx.MockRouter
) -> None:
    monkeypatch.setattr(settings, "LOKI_ENABLED", True)
    route = respx_mock.get(path="/loki/api/v1/query_range").mock(
        return_value=httpx.Response(200, json={"status": "success", "data": {"resultType": "streams", "result": []}})
    )

    await LokiClient().get_recent_calls(
        user_id='zoë"\\test\n1',
        tenant_id='café"\\north\n2',
        tool_id='weather☀"\\daily\n3',
        status='success✓"\\ok\n4',
        level='infoΔ"\\detail\n5',
        search='résumé.*"\\d+\n6',
    )

    assert route.calls.last.request.url.params["query"] == (
        r'{job="stoa-gateway",user_id="zoë\"\\test\n1",tenant_id="café\"\\north\n2"} | json'
        r' | tool_id="weather☀\"\\daily\n3"'
        r' | status="success✓\"\\ok\n4"'
        r' | level="infoΔ\"\\detail\n5"'
        r' |~ "résumé.*\"\\d+\n6"'
    )
