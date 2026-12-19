import asyncio
from datetime import UTC, datetime

import respx

from src.adapters.gravitee.telemetry import GraviteeTelemetryAdapter


def test_regression_gravitee_timestamp_overflow() -> None:
    adapter = GraviteeTelemetryAdapter({"auth_config": {"username": "u", "password": "p"}})
    entries = [
        {"timestamp": 10**30, "path": "/first"},
        {"timestamp": 1000, "path": "/second"},
    ]
    with respx.mock as router:
        router.get().respond(json={"logs": entries})
        logs = asyncio.run(adapter.get_access_logs(since=datetime(1970, 1, 1, tzinfo=UTC)))

    assert [(log["path"], log["timestamp"]) for log in logs] == [
        ("/first", ""),
        ("/second", "1970-01-01T00:00:01+00:00"),
    ]
