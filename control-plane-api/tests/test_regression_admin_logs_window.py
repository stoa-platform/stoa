# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from src.core.pii import PIIMasker
from src.services.admin_logs_service import AdminLogsService


async def test_regression_admin_logs_end_only() -> None:
    loki = AsyncMock()
    loki.query_range.return_value = []
    end = datetime(2020, 1, 1, 12, tzinfo=UTC)

    await AdminLogsService(loki, PIIMasker()).query_logs(end_time=end)

    loki.query_range.assert_awaited_once()
    assert loki.query_range.await_args.kwargs["start"] == end - timedelta(hours=1)
    assert loki.query_range.await_args.kwargs["end"] == end


async def test_regression_admin_logs_inverted_window() -> None:
    loki = AsyncMock()
    end = datetime(2020, 1, 1, 12, tzinfo=UTC)

    with pytest.raises(ValueError, match="start_time"):
        await AdminLogsService(loki, PIIMasker()).query_logs(start_time=end + timedelta(seconds=1), end_time=end)
    loki.query_range.assert_not_called()
