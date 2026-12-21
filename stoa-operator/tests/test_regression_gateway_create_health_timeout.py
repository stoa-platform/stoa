# SPDX-License-Identifier: Apache-2.0
"""CAB-3187: a failed health check must not replay gateway registration."""

import logging

import httpx
import kopf
import pytest
from src.cp_client import ControlPlaneClient
from src.handlers import gateway_instance

BASE_URL = "https://sample.invalid"
REGISTER_URL = f"{BASE_URL}/v1/admin/gateways"


@pytest.fixture
def client(monkeypatch):
    client = ControlPlaneClient(BASE_URL, "")
    monkeypatch.setattr(gateway_instance, "cp_client", client)
    return client


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectError])
async def test_regression_cab_3187_health_failure_keeps_registration(
    client, httpx_mock, caplog, error
):
    httpx_mock.add_response(method="POST", url=REGISTER_URL, status_code=201, json={"id": "gw-123"})
    httpx_mock.add_exception(
        error("private-network-detail"), method="POST", url=f"{REGISTER_URL}/gw-123/health"
    )
    patch = kopf.Patch()

    result = await gateway_instance.on_gwi_create(
        spec={}, name="test-gw", namespace="default", patch=patch
    )

    assert "registered" in result["message"]
    assert patch.status["cpGatewayId"] == "gw-123"
    assert patch.status["phase"] == "offline"
    assert patch.status["error"] == ""
    assert len(httpx_mock.get_requests(method="POST", url=REGISTER_URL)) == 1
    assert client._client is None
    assert any(r.levelno == logging.WARNING and error.__name__ in r.message for r in caplog.records)
    assert "private-network-detail" not in caplog.text


@pytest.mark.parametrize("error, delay", [(httpx.ConnectError("unreachable"), 60), (None, 30)])
async def test_regression_cab_3187_registration_failure_retries(client, httpx_mock, error, delay):
    if error is None:
        httpx_mock.add_response(method="POST", url=REGISTER_URL, status_code=503)
    else:
        httpx_mock.add_exception(error, method="POST", url=REGISTER_URL)
    patch = kopf.Patch()

    with pytest.raises(kopf.TemporaryError) as caught:
        await gateway_instance.on_gwi_create(
            spec={}, name="test-gw", namespace="default", patch=patch
        )

    assert caught.value.delay == delay
    assert patch.status["phase"] == "error"
    assert client._client is None
