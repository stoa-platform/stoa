# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for the daily quota retry delay at UTC year rollover (CAB-2839)."""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from src.dependencies.quota import check_quota


class TestCheckQuota:
    async def test_regression_cab_2839_daily_limit_resets_at_utc_midnight(self) -> None:
        db = AsyncMock()
        limits = {"daily_request_limit": 10, "monthly_request_limit": None}
        usage = MagicMock(request_count_daily=10)

        with (
            patch("src.dependencies.quota._get_plan_limits", new=AsyncMock(return_value=limits)),
            patch("src.dependencies.quota.QuotaUsageRepository") as mock_repo,
            patch("src.dependencies.quota.datetime") as mock_datetime,
        ):
            mock_repo.return_value.get_or_create = AsyncMock(return_value=usage)
            mock_datetime.utcnow.return_value = datetime.fromisoformat("2026-12-31T23:59:30")

            with pytest.raises(HTTPException) as exc_info:
                await check_quota(uuid4(), "acme", db, 0)

        assert exc_info.value.status_code == 429
        assert exc_info.value.headers is not None
        assert exc_info.value.headers["Retry-After"] == "30"
        assert exc_info.value.detail["resets_at"] == "2027-01-01T00:00:00"
