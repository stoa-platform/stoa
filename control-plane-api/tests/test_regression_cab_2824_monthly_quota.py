# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for rejecting requests at the monthly quota limit (CAB-2824)."""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from src.dependencies.quota import check_quota


class TestCheckQuota:
    async def test_regression_cab_2824_monthly_limit_returns_retry_after_without_increment(self) -> None:
        db = AsyncMock()
        limits = {"daily_request_limit": None, "monthly_request_limit": 1000}
        usage = MagicMock(request_count_daily=0, request_count_monthly=1000)

        with (
            patch("src.dependencies.quota._get_plan_limits", new=AsyncMock(return_value=limits)),
            patch("src.dependencies.quota.QuotaUsageRepository") as mock_repo,
            patch("src.dependencies.quota.datetime") as mock_datetime,
        ):
            repo = mock_repo.return_value
            repo.get_or_create = AsyncMock(return_value=usage)
            repo.increment = AsyncMock()
            mock_datetime.utcnow.return_value = datetime.fromisoformat("2026-06-15T12:00:00")

            with pytest.raises(HTTPException) as exc_info:
                await check_quota(uuid4(), "acme", db, 0)

        assert exc_info.value.status_code == 429
        assert exc_info.value.headers is not None
        assert exc_info.value.headers["Retry-After"] == "1339200"
        assert exc_info.value.detail["resets_at"] == "2026-07-01T00:00:00"
        assert exc_info.value.detail["detail"] == "Monthly request limit exceeded"
        repo.increment.assert_not_called()
        repo.increment.assert_not_awaited()
