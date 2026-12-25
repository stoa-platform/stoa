# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""A binding that points at another API or gateway moves its deployment."""

import kopf
import pytest
from src.cp_client import ControlPlaneClient
from src.handlers import gateway_binding

from tests.fake_control_plane import BASE_URL, FakeControlPlane

V1_ON_ONE = "tenant-a.payments-1.0.0@id-one"
START = {"api": ("Payments", "1.0.0"), "gateway": "one", "tenant": "tenant-a"}


@pytest.fixture
def control_plane(httpx_mock, monkeypatch):
    fake = FakeControlPlane()
    httpx_mock.add_callback(fake.handle, is_reusable=True, is_optional=True)
    monkeypatch.setattr(gateway_binding, "cp_client", ControlPlaneClient(BASE_URL, ""))
    fake.add_gateway("one")
    fake.add_gateway("two")
    for tenant, name, version in [
        ("tenant-a", "Payments", "1.0.0"),
        ("tenant-a", "Payments", "2.0.0"),
        ("tenant-a", "Refunds", "1.0.0"),
        ("tenant-b", "Payments", "1.0.0"),
    ]:
        fake.add_api(tenant, name, version)
    fake.deployments[V1_ON_ONE] = {"id": V1_ON_ONE, "sync_status": "synced"}
    return fake


def body(api, gateway, tenant, **spec):
    name, version = api
    return {
        "metadata": {"labels": {"gostoa.dev/tenant": tenant}},
        "spec": {
            "apiRef": {"name": name, "version": version},
            "gatewayRef": {"name": gateway},
            **spec,
        },
    }


async def update(old, new, status):
    """Run the handler, then store its status as Kubernetes does, also after an error."""
    patch = kopf.Patch()
    try:
        await gateway_binding.on_gwb_update(
            spec=new["spec"],
            old=old,
            new=new,
            labels=new["metadata"]["labels"],
            name="binding",
            namespace="stoa-system",
            status=dict(status),
            diff=None,
            patch=patch,
        )
    finally:
        status.update(patch.status)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"api": ("Refunds", "1.0.0")}, "tenant-a.refunds-1.0.0@id-one"),
        ({"api": ("Payments", "2.0.0")}, "tenant-a.payments-2.0.0@id-one"),
        ({"gateway": "two"}, "tenant-a.payments-1.0.0@id-two"),
        ({"tenant": "tenant-b"}, "tenant-b.payments-1.0.0@id-one"),
    ],
)
async def test_regression_changed_reference_moves_the_deployment(control_plane, change, expected):
    status = {"gatewayResourceId": V1_ON_ONE}
    await update(body(**START), body(**{**START, **change}), status)
    assert list(control_plane.deployments) == [expected]
    assert status["gatewayResourceId"] == expected
    assert status["syncStatus"] == "synced"
    # The new one is accepted before the old one goes, and is sent again after it.
    assert [call for call in control_plane.calls if not call.startswith("GET")] == [
        "POST /v1/admin/deployments",
        f"DELETE /v1/admin/deployments/{V1_ON_ONE}",
        f"POST /v1/admin/deployments/{expected}/sync",
    ]


async def test_regression_unknown_reference_keeps_the_deployment(control_plane):
    status = {"gatewayResourceId": V1_ON_ONE}
    typo = body(**{**START, "api": ("Paymets", "1.0.0")})
    with pytest.raises(kopf.PermanentError):
        await update(body(**START), typo, status)
    assert list(control_plane.deployments) == [V1_ON_ONE]
    assert status["gatewayResourceId"] == V1_ON_ONE
    assert status["syncError"] == "API not found in catalog"

    # Back to the first reference: the deployment is already the right one.
    await update(typo, body(**START), status)
    assert list(control_plane.deployments) == [V1_ON_ONE]
    assert status["syncError"] == ""


@pytest.mark.parametrize(
    "failures", [["GET"], ["POST"], ["DELETE"], ["/sync"], ["DELETE", "/sync"]]
)
async def test_regression_move_ends_after_a_retry(control_plane, failures):
    status = {"gatewayResourceId": V1_ON_ONE}
    old, new = body(**START), body(**{**START, "gateway": "two"})
    control_plane.failures = list(failures)
    for _ in failures:
        with pytest.raises(kopf.TemporaryError):
            await update(old, new, status)
        assert status["gatewayResourceId"] in control_plane.deployments
    await update(old, new, status)
    assert list(control_plane.deployments) == ["tenant-a.payments-1.0.0@id-two"]
    assert status["gatewayResourceId"] == "tenant-a.payments-1.0.0@id-two"


async def test_regression_corrected_reference_deploys_for_the_first_time(control_plane):
    control_plane.deployments.clear()
    status = {}
    await update(body(**{**START, "api": ("Paymets", "1.0.0")}), body(**START), status)
    assert status["gatewayResourceId"] == V1_ON_ONE


async def test_other_changes_only_sync(control_plane):
    status = {"gatewayResourceId": V1_ON_ONE}
    await update(body(**START), body(**START, policies=[{"name": "limit"}]), status)
    assert control_plane.calls == [f"POST /v1/admin/deployments/{V1_ON_ONE}/sync"]
