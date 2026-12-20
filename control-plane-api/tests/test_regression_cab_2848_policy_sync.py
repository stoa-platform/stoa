# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression coverage for adapter-reported policy failures (CAB-2848)."""

from unittest.mock import AsyncMock

import pytest

from src.adapters.gateway_adapter_interface import AdapterResult, GatewayAdapterInterface
from src.models.gateway_deployment import PolicySyncStatus
from tests.test_worker_sync_engine import _mock_deployment, _mock_policy_repo, _run_policy_sync


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="The worker ignores failed policy upsert results")
async def test_regression_cab_2848_failed_policy_result_marks_policy_sync_as_partial() -> None:
    deployment = _mock_deployment()
    adapter = AsyncMock(spec=GatewayAdapterInterface)
    adapter.sync_api.return_value = AdapterResult(success=True)
    error = "Gateway rejected tenant limit"
    adapter.upsert_policy.side_effect = [AdapterResult(success=False, error=error), AdapterResult(success=True)]

    await _run_policy_sync(deployment, adapter, _mock_policy_repo("tenant-limit", "api-limit"))

    assert deployment.policy_sync_status == PolicySyncStatus.PARTIAL
    assert error in (deployment.policy_sync_error or "")
