# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import asyncio
import os
import time
from datetime import UTC, timedelta
from unittest.mock import patch

import respx

from src.services.loki_client import LokiClient


def test_regression_loki_default_windows_are_utc() -> None:
    client = LokiClient()
    client._enabled = True
    try:
        with patch.dict(os.environ, TZ="Europe/Paris"), respx.mock() as router:
            time.tzset()
            route = router.get(path="/loki/api/v1/query_range").respond(
                200, json={"status": "success", "data": {"resultType": "streams", "result": []}}
            )
            for query, days in ((client.get_recent_calls, 7), (client.get_recent_activity, 30)):
                with patch.object(client, "query_range", wraps=client.query_range) as query_range:
                    before = time.time_ns()
                    asyncio.run(query(user_id="user", tenant_id="tenant"))
                    after = time.time_ns()

                _, start, end = query_range.await_args.args
                assert start.tzinfo is end.tzinfo is UTC
                assert end - start == timedelta(days=days)
                params = route.calls.last.request.url.params
                assert before <= int(params["end"]) <= after
                assert before <= int(params["start"]) + days * 86_400 * 10**9 <= after
    finally:
        time.tzset()
