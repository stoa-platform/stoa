# SPDX-License-Identifier: Apache-2.0
"""CAB-3217: health check RequestError must not fail gateway update or resume."""

import logging

import httpx
import kopf
import pytest
from src.cp_client import ControlPlaneClient
from src.handlers import gateway_instance
from src.metrics import RECONCILIATIONS_TOTAL

BASE_URL = "https://sample.invalid"
GATEWAY_URL = f"{BASE_URL}/v1/admin/gateways/gw-123"
HEALTH_URL = f"{GATEWAY_URL}/health"


@pytest.fixture
def client(monkeypatch):
    client = ControlPlaneClient(BASE_URL, "")
    monkeypatch.setattr(gateway_instance, "cp_client", client)
    return client


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
async def test_regression_cab_3217_update_health_request_error_sets_offline(
    client, httpx_mock, mocker, caplog, error
):
    httpx_mock.add_response(method="PUT", url=GATEWAY_URL, status_code=200, json={"id": "gw-123"})
    httpx_mock.add_exception(error("private-network-detail"), method="POST", url=HEALTH_URL)
    spy = mocker.spy(gateway_instance, "record_reconciliation")
    success_before = RECONCILIATIONS_TOTAL.labels(
        kind="gwi", action="update", result="success"
    )._value.get()
    error_before = RECONCILIATIONS_TOTAL.labels(
        kind="gwi", action="update", result="error"
    )._value.get()

    patch = kopf.Patch()
    old_spec = {"baseUrl": "http://gw:8080"}
    new_spec = {"baseUrl": "http://gw:8081"}

    result = await gateway_instance.on_gwi_update(
        spec=new_spec,
        old={"spec": old_spec},
        new={"spec": new_spec},
        name="test-gw",
        namespace="default",
        status={"cpGatewayId": "gw-123", "phase": "online"},
        diff=[],
        patch=patch,
    )

    assert "updated" in result["message"]
    assert patch.status["phase"] == "offline"
    assert patch.status["error"] == ""
    assert "lastHealthCheck" in patch.status
    assert spy.call_count == 1
    assert spy.call_args.args[:3] == ("gwi", "update", "success")
    assert (
        RECONCILIATIONS_TOTAL.labels(kind="gwi", action="update", result="success")._value.get()
        == success_before + 1
    )
    assert (
        RECONCILIATIONS_TOTAL.labels(kind="gwi", action="update", result="error")._value.get()
        == error_before
    )
    assert len(httpx_mock.get_requests(method="PUT", url=GATEWAY_URL)) == 1
    assert client._client is None
    assert any(r.levelno == logging.WARNING and error.__name__ in r.message for r in caplog.records)
    assert "private-network-detail" not in caplog.text


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
async def test_regression_cab_3217_resume_health_request_error_sets_offline(
    client, httpx_mock, mocker, caplog, error
):
    httpx_mock.add_response(method="GET", url=GATEWAY_URL, status_code=200, json={"id": "gw-123"})
    httpx_mock.add_exception(error("private-network-detail"), method="POST", url=HEALTH_URL)
    spy = mocker.spy(gateway_instance, "record_reconciliation")
    success_before = RECONCILIATIONS_TOTAL.labels(
        kind="gwi", action="resume", result="success"
    )._value.get()
    error_before = RECONCILIATIONS_TOTAL.labels(
        kind="gwi", action="resume", result="error"
    )._value.get()

    patch = kopf.Patch()

    await gateway_instance.on_gwi_resume(
        spec={},
        status={"cpGatewayId": "gw-123", "phase": "online"},
        name="test-gw",
        namespace="default",
        patch=patch,
    )

    assert patch.status["phase"] == "offline"
    assert patch.status["error"] == ""
    assert "lastHealthCheck" in patch.status
    assert spy.call_count == 1
    assert spy.call_args.args[:3] == ("gwi", "resume", "success")
    assert (
        RECONCILIATIONS_TOTAL.labels(kind="gwi", action="resume", result="success")._value.get()
        == success_before + 1
    )
    assert (
        RECONCILIATIONS_TOTAL.labels(kind="gwi", action="resume", result="error")._value.get()
        == error_before
    )
    assert len(httpx_mock.get_requests(method="GET", url=GATEWAY_URL)) == 1
    assert client._client is None
    assert any(r.levelno == logging.WARNING and error.__name__ in r.message for r in caplog.records)
    assert "private-network-detail" not in caplog.text


@pytest.mark.parametrize("error, delay", [(httpx.ConnectError("unreachable"), 60), (None, 30)])
async def test_regression_cab_3217_update_api_failure_retries(
    client, httpx_mock, mocker, error, delay
):
    if error is None:
        httpx_mock.add_response(method="PUT", url=GATEWAY_URL, status_code=503)
    else:
        httpx_mock.add_exception(error, method="PUT", url=GATEWAY_URL)
    spy = mocker.spy(gateway_instance, "record_reconciliation")

    patch = kopf.Patch()
    old_spec = {"baseUrl": "http://gw:8080"}
    new_spec = {"baseUrl": "http://gw:8081"}

    with pytest.raises(kopf.TemporaryError) as caught:
        await gateway_instance.on_gwi_update(
            spec=new_spec,
            old={"spec": old_spec},
            new={"spec": new_spec},
            name="test-gw",
            namespace="default",
            status={"cpGatewayId": "gw-123"},
            diff=[],
            patch=patch,
        )

    assert caught.value.delay == delay
    assert patch.status["error"]
    assert spy.call_count == 1
    assert spy.call_args.args[:3] == ("gwi", "update", "error")
    assert client._client is None
