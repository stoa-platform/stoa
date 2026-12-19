# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from unittest.mock import Mock

import pytest

from src.core.pii import PIIMasker
from src.services.admin_logs_service import AdminLogsService
from src.services.loki_client import LokiClient


@pytest.mark.parametrize("raw_line", ["[]", "null", '{"fields": null}', '"text"'])
async def test_regression_admin_logs_json_mixed_batch(raw_line: str) -> None:
    loki = Mock(spec=LokiClient)
    labels = {"job": "stoa-gateway", "level": "warn"}
    loki.query_range.return_value = [
        {"raw": '{"message": "first"}'},
        {"raw": raw_line, "labels": labels},
        {
            "raw": '{"message": "outer", "level": "info", "fields": {"message": "last", "level": "debug"}}',
            "labels": labels,
        },
    ]

    result = await AdminLogsService(loki, PIIMasker()).query_logs()

    assert result.total == 3
    assert [entry.message for entry in result.logs] == ["first", raw_line, "last"]
    assert result.logs[1].service == "stoa-gateway"
    assert result.logs[1].level == "warn"
    assert result.logs[2].level == "debug"


async def test_regression_admin_logs_json_preserves_top_level_fields_and_masks_raw_text() -> None:
    loki = Mock(spec=LokiClient)
    loki.query_range.return_value = [
        {"raw": '{"fields": ["other"], "message": "top level"}'},
        {"raw": '"user@example.org"'},
    ]

    result = await AdminLogsService(loki, PIIMasker()).query_logs()

    assert [entry.message for entry in result.logs] == ["top level", '"u***@e***.org"']
