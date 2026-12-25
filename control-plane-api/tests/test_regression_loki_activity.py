# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import httpx
import pytest
import respx

from src.config import settings
from src.services.loki_client import LokiClient


async def test_regression_loki_activity_escapes_both_labels(
    monkeypatch: pytest.MonkeyPatch, respx_mock: respx.MockRouter
) -> None:
    monkeypatch.setattr(settings, "LOKI_ENABLED", True)
    route = respx_mock.get(path="/loki/api/v1/query_range").mock(
        return_value=httpx.Response(200, json={"status": "success", "data": {"resultType": "streams", "result": []}})
    )

    await LokiClient().get_recent_activity(tenant_id='café"\\north\n1', user_id='zoë"\\test\n2')

    assert route.calls.last.request.url.params["query"] == (
        r'{job=~"stoa-gateway|control-plane-api",tenant_id="café\"\\north\n1",user_id="zoë\"\\test\n2"} '
        '| json | event_type=~"subscription.*|api.call|key.rotated"'
    )
