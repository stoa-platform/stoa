# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""A binding deploys the API of its tenant, in its version, wherever it is in the catalog."""

import kopf
import pytest
from src.cp_client import ControlPlaneClient
from src.handlers import gateway_binding
from src.handlers.gateway_instance import _spec_to_registration

from tests.fake_control_plane import BASE_URL, FakeControlPlane


@pytest.fixture
def control_plane(httpx_mock, monkeypatch):
    fake = FakeControlPlane()
    httpx_mock.add_callback(fake.handle, is_reusable=True, is_optional=True)
    monkeypatch.setattr(gateway_binding, "cp_client", ControlPlaneClient(BASE_URL, ""))
    fake.add_gateway("shared")
    fake.add_gateway("owned-by-b", tenant_id="tenant-b")
    return fake


async def create(gateway="shared", version=None, tenant=None, name="Payments", patch=None):
    api_ref = {"name": name, "version": version} if version else {"name": name}
    patch = kopf.Patch() if patch is None else patch
    await gateway_binding.on_gwb_create(
        spec={"apiRef": api_ref, "gatewayRef": {"name": gateway}},
        name="binding",
        namespace="stoa-system",
        labels={"gostoa.dev/tenant": tenant} if tenant else {},
        patch=patch,
    )
    return patch.status["gatewayResourceId"]


async def test_regression_label_selects_the_tenant(control_plane):
    control_plane.add_api("tenant-a", "Payments")
    expected = control_plane.add_api("tenant-b", "Payments")
    assert await create(tenant="tenant-b") == f"{expected}@id-shared"


async def test_regression_gateway_owner_selects_the_tenant(control_plane):
    control_plane.add_api("tenant-a", "Payments")
    expected = control_plane.add_api("tenant-b", "Payments")
    assert await create(gateway="owned-by-b") == f"{expected}@id-owned-by-b"


async def test_regression_version_selects_the_api(control_plane):
    control_plane.add_api("tenant-a", "Payments", "1.0.0")
    expected = control_plane.add_api("tenant-a", "Payments", "2.0.0")
    assert await create(version="2.0.0") == f"{expected}@id-shared"


@pytest.mark.parametrize("second", [("tenant-b", "1.0.0"), ("tenant-a", "2.0.0")])
async def test_regression_ambiguous_reference_is_refused(control_plane, second):
    control_plane.add_api("tenant-a", "Payments", "1.0.0")
    control_plane.add_api(second[0], "Payments", second[1])
    with pytest.raises(kopf.PermanentError, match="several"):
        await create()
    assert control_plane.deployments == {}


async def test_regression_refusal_is_in_the_status(control_plane):
    patch = kopf.Patch()
    with pytest.raises(kopf.PermanentError):
        await create(patch=patch)
    assert patch.status["syncStatus"] == "error"
    assert patch.status["syncError"] == "API not found in catalog"


async def test_regression_gateway_of_another_tenant_is_refused(control_plane):
    control_plane.add_api("tenant-a", "Payments")
    with pytest.raises(kopf.PermanentError, match="another tenant"):
        await create(gateway="owned-by-b", tenant="tenant-a")
    assert control_plane.deployments == {}


@pytest.mark.parametrize(
    ("missing", "tenant"), [("version", "tenant-a"), ("tenant", "tenant-c"), ("name", "tenant-a")]
)
async def test_regression_no_match_is_refused(control_plane, missing, tenant):
    control_plane.add_api("tenant-a", "Payments", "1.0.0")
    version = "9.9.9" if missing == "version" else None
    name = "Refunds" if missing == "name" else "Payments"
    with pytest.raises(kopf.PermanentError, match="not found"):
        await create(version=version, tenant=tenant, name=name)


@pytest.mark.parametrize("display_name", ["Payments", "Pay by card"])
@pytest.mark.parametrize("version", [None, "1.0.0"])
async def test_regression_api_after_the_first_entries(control_plane, version, display_name):
    for index in range(1100):
        control_plane.add_api("tenant-a", f"Api {index:04}")
    expected = control_plane.add_api("tenant-a", "Payments", display_name=display_name)
    assert await create(tenant="tenant-a", version=version) == f"{expected}@id-shared"
    assert control_plane.calls.count("GET /v1/admin/catalog/apis") == 3


@pytest.mark.parametrize("version", [None, "1.0.0"])
async def test_regression_large_catalog_needs_a_tenant(control_plane, version):
    control_plane.add_api("tenant-a", "Payments")
    for index in range(200):
        control_plane.add_api("tenant-a", f"Api {index:04}")
    control_plane.add_api("tenant-b", "Payments", display_name="Pay by card")
    with pytest.raises(kopf.PermanentError, match="without a tenant"):
        await create(version=version)
    assert control_plane.deployments == {}


async def test_regression_ambiguity_after_the_first_entries(control_plane):
    control_plane.add_api("tenant-a", "Payments", "1.0.0")
    for index in range(199):
        control_plane.add_api("tenant-a", f"Api {index:04}")
    control_plane.add_api("tenant-a", "Payments", "2.0.0", display_name="Pay by card")
    with pytest.raises(kopf.PermanentError, match="several"):
        await create(tenant="tenant-a")


async def test_regression_draft_after_the_first_entries_is_refused(control_plane):
    for index in range(200):
        control_plane.add_api("tenant-a", f"Api {index:04}")
    control_plane.add_api("tenant-a", "Payments", status="draft")
    with pytest.raises(kopf.PermanentError, match="not found"):
        await create(tenant="tenant-a")


@pytest.mark.parametrize(("spec", "expected"), [({"tenantId": "tenant-b"}, "tenant-b"), ({}, None)])
def test_regression_gateway_is_registered_with_its_tenant(spec, expected):
    assert _spec_to_registration(spec, "gateway").get("tenant_id") == expected
