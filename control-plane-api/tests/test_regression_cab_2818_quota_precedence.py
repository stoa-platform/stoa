"""Regression coverage for quota limit precedence (CAB-2818)."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from src.dependencies.quota import check_quota


class TestCheckQuota:
    async def test_regression_cab_2818_daily_limit_takes_precedence(self) -> None:
        db = AsyncMock()
        consumer_id = uuid4()
        limits = {"daily_request_limit": 100, "monthly_request_limit": 1000}
        usage = MagicMock(request_count_daily=100, request_count_monthly=1001)

        with (
            patch("src.dependencies.quota._get_plan_limits", new=AsyncMock(return_value=limits)),
            patch("src.dependencies.quota.QuotaUsageRepository") as mock_repo,
        ):
            mock_repo.return_value.get_or_create = AsyncMock(return_value=usage)
            mock_repo.return_value.increment = AsyncMock()

            with pytest.raises(HTTPException) as exc_info:
                await check_quota(consumer_id, "acme", db, 0)

        assert exc_info.value.status_code == 429
        assert exc_info.value.detail["error"] == "quota_exceeded"
        assert "daily" in exc_info.value.detail["detail"].lower()
        mock_repo.return_value.increment.assert_not_called()
