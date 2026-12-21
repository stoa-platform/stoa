# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for GatewayBinding create syncAttempts tracking (CAB-3254)."""

from unittest.mock import AsyncMock, patch

import httpx
import kopf
import pytest
from src.handlers.gateway_binding import on_gwb_create


def _configure_cp_error(mock_cp) -> None:
    mock_cp.connect = AsyncMock()
    mock_cp.close = AsyncMock()
    mock_cp.get_gateway_by_name = AsyncMock(return_value={"id": "gw-1", "name": "kong-prod"})
    mock_cp.get_catalog_entries = AsyncMock(return_value=[{"id": "cat-1", "api_name": "petstore"}])
    mock_cp.create_deployment = AsyncMock(
        side_effect=httpx.HTTPStatusError(
            "Server Error",
            request=httpx.Request("POST", "http://test"),
            response=httpx.Response(500, text="Internal Server Error"),
        )
    )


# regression for CAB-3254
@pytest.mark.asyncio
@patch("src.handlers.gateway_binding.cp_client")
async def test_regression_cab_3254_increments_sync_attempts_from_status(mock_cp):
    _configure_cp_error(mock_cp)

    gwb_patch = kopf.Patch()
    spec = {"apiRef": {"name": "petstore"}, "gatewayRef": {"name": "kong-prod"}}
    with pytest.raises(kopf.TemporaryError):
        await on_gwb_create(
            spec=spec,
            name="petstore-kong",
            namespace="stoa-system",
            patch=gwb_patch,
            status={"syncAttempts": 2},
        )

    assert gwb_patch.status["syncAttempts"] == 3
    assert gwb_patch.status["syncStatus"] == "error"


# regression for CAB-3254
@pytest.mark.asyncio
@patch("src.handlers.gateway_binding.cp_client")
async def test_regression_cab_3254_initializes_sync_attempts_when_status_is_none(mock_cp):
    _configure_cp_error(mock_cp)

    gwb_patch = kopf.Patch()
    spec = {"apiRef": {"name": "petstore"}, "gatewayRef": {"name": "kong-prod"}}
    with pytest.raises(kopf.TemporaryError):
        await on_gwb_create(
            spec=spec,
            name="petstore-kong",
            namespace="stoa-system",
            patch=gwb_patch,
            status=None,
        )

    assert gwb_patch.status["syncAttempts"] == 1
    assert gwb_patch.status["syncStatus"] == "error"
