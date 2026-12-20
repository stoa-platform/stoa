"""Reconciliation messages and retry timing (CAB-3095)."""

import logging
from contextlib import nullcontext

import httpx
import kopf
import pytest
from src.cp_client import ControlPlaneClient
from src.handlers import gateway_binding, gateway_instance

ACTIONS = ("create", "update", "delete", "resume", "timer")
CASES = [(gateway_binding, "gwb", action) for action in (*ACTIONS, "remediate")]
CASES += [(gateway_instance, "gwi", action) for action in ACTIONS]


@pytest.mark.parametrize("module,kind,action", CASES)
@pytest.mark.parametrize("delay", [30, 60])
async def test_regression_cab_3095_reconciliation_messages(
    module, kind, action, delay, httpx_mock, monkeypatch, caplog
):
    caplog.set_level(logging.DEBUG)
    client = ControlPlaneClient("https://sample.invalid", "")
    monkeypatch.setattr(module, "cp_client", client)
    if action == "remediate":
        httpx_mock.add_response(json={"sync_status": "drifted"})
    if delay == 30:
        httpx_mock.add_response(status_code=503, text="sample-body")
        detail = "status=503 error=HTTPStatusError"
    else:
        httpx_mock.add_exception(httpx.ConnectError("sample-network"))
        detail = "status=unavailable error=ConnectError"

    patch = kopf.Patch()
    status = {"gatewayResourceId": "sample-dep", "cpGatewayId": "sample-id", "syncStatus": "synced"}
    spec = {"baseUrl": "sample-url", "gatewayRef": {"name": "sample-ref"}}
    event = "timer" if action == "remediate" else action
    handler = getattr(module, f"on_{kind}_{event}")
    retry = action in ("create", "update", "delete")
    args = {"name": "sample-name", "namespace": "sample-ns", "status": status, "patch": patch}
    expected = pytest.raises(kopf.TemporaryError) if retry else nullcontext()
    with expected as caught:
        await handler(spec=spec, old={}, new={"spec": spec}, diff=None, **args)

    assert "sample" not in caplog.text
    message = caplog.messages[-1]
    assert message.startswith(kind.upper())
    assert message.endswith(f"failed {detail}")
    if retry:
        assert caught.value.delay == delay
        assert str(caught.value) == message
        assert caught.value.__suppress_context__
    if action != "delete":
        assert patch.status["syncError" if kind == "gwb" else "error"] == message


@pytest.mark.parametrize("handler", [gateway_binding.on_gwb_update, gateway_instance.on_gwi_update])
async def test_regression_cab_3095_missing_id_delay(handler):
    with pytest.raises(kopf.TemporaryError) as caught:
        await handler(
            spec={},
            old={},
            new={"spec": {"a": 1}},
            name="sample-name",
            namespace="sample-ns",
            status={},
            diff=None,
            patch=kopf.Patch(),
        )
    assert caught.value.delay == 15
    assert "sample" not in str(caught.value)


def test_regression_cab_3095_transport_warnings_kept(caplog):
    caplog.set_level(logging.DEBUG)
    for name in ("src.cp_client", "httpx", "httpcore.http11"):
        logging.getLogger(name).info("sample-detail")
        logging.getLogger(name).warning("kept")
    assert caplog.messages == ["kept"] * 3
