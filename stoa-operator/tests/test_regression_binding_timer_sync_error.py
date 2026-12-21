# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""GatewayBinding timer recovery after a failed deployment read (CAB-3189)."""

import logging

import httpx
import kopf
import pytest
from src.cp_client import ControlPlaneClient
from src.handlers import gateway_binding


@pytest.fixture
def timer(monkeypatch, mocker, caplog):
    caplog.set_level(logging.INFO, logger=gateway_binding.__name__)
    client = ControlPlaneClient("https://sample.invalid", "")
    monkeypatch.setattr(gateway_binding, "cp_client", client)
    force_sync = mocker.spy(client, "force_sync_deployment")

    async def run(status):
        patch = kopf.Patch()
        await gateway_binding.on_gwb_timer(
            spec={}, status=status, name="binding", namespace="stoa-system", patch=patch
        )
        status.update(patch.status)
        force_sync.assert_not_called()

    return run


@pytest.mark.parametrize("previous_sync", ["synced", "pending", "unknown"])
async def test_regression_cab_3189_clears_read_error_without_recovery_log(
    previous_sync, timer, httpx_mock, caplog
):
    status = {"gatewayResourceId": "dep-1", "syncStatus": previous_sync}
    httpx_mock.add_exception(httpx.ConnectError("unavailable"))
    httpx_mock.add_response(json={"sync_status": "synced"})

    await timer(status)
    assert "ConnectError" in status["syncError"]
    assert status["syncStatus"] == previous_sync

    await timer(status)
    assert status["syncStatus"] == "synced"
    assert status["syncError"] == ""
    assert "GWB recovery succeeded" not in caplog.messages


async def test_regression_cab_3189_logs_recovery_from_error(timer, httpx_mock, caplog):
    status = {"gatewayResourceId": "dep-1", "syncStatus": "error"}
    httpx_mock.add_response(status_code=503)
    httpx_mock.add_response(json={"sync_status": "synced"})

    await timer(status)
    assert "status=503" in status["syncError"]
    assert "GWB recovery succeeded" not in caplog.messages

    await timer(status)
    assert status["syncStatus"] == "synced"
    assert status["syncError"] == ""
    assert caplog.messages.count("GWB recovery succeeded") == 1
