# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""A binding that points at another API or gateway moves its deployment."""

import asyncio
from copy import deepcopy

import kopf
import pytest
from kopf._cogs.clients import api
from src.cp_client import ControlPlaneClient
from src.handlers import gateway_binding

from tests.fake_control_plane import BASE_URL, FakeControlPlane

V1_ON_ONE = "tenant-a.payments-1.0.0@id-one"
START = {"api": ("Payments", "1.0.0"), "gateway": "one", "tenant": "tenant-a"}


statuses = {}


@pytest.fixture(autouse=True)
def kubernetes(monkeypatch):
    """Apply immediate status patches separately from kopf's end-of-handler patch."""
    statuses.clear()

    async def patch(url, *, payload, headers, **kwargs):
        uid = payload["metadata"]["uid"]
        base = "/apis/gostoa.dev/v1alpha1/namespaces/stoa-system/gatewaybindings"
        assert url == f"{base}/{uid}/status"
        assert headers["Content-Type"] == "application/merge-patch+json"
        stored = statuses[uid]
        for key, value in payload["status"].items():
            if key == "actualState":
                stored.setdefault(key, {}).update(value)
            else:
                stored[key] = value
        return {"metadata": {"uid": uid}, "status": deepcopy(stored)}

    monkeypatch.setattr(api, "patch", patch)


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
    state = {"api_name": "Payments", "version": "1.0.0"}
    fake.deployments[V1_ON_ONE] = {"id": V1_ON_ONE, "sync_status": "synced", "desired_state": state}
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


async def call(action, binding, status, uid="b1", old=None, *, lose_patch=False):
    """Fill the index, run a handler and store its status, also after an error, like kopf."""
    patch = kopf.Patch()
    statuses[uid] = status
    meta = {**binding["metadata"], "name": uid, "namespace": "stoa-system"}
    if action == "delete":
        meta["deletionTimestamp"] = "2026-01-01T00:00:00Z"
    await gateway_binding.gwb_deployments(uid=uid, status=status, meta=meta)
    try:
        await getattr(gateway_binding, f"on_gwb_{action}")(
            spec=binding["spec"],
            old=old,
            new=binding,
            labels=binding["metadata"]["labels"],
            name=uid,
            namespace="stoa-system",
            uid=uid,
            status=deepcopy(status),
            diff=None,
            patch=patch,
        )
    finally:
        if not lose_patch:
            status.update(patch.status)


async def update(old, new, status, uid="b1"):
    await call("update", new, status, uid, old)


MOVES = [
    ({"api": ("Refunds", "1.0.0")}, "tenant-a.refunds-1.0.0@id-one"),
    ({"api": ("Payments", "2.0.0")}, "tenant-a.payments-2.0.0@id-one"),
    ({"gateway": "two"}, "tenant-a.payments-1.0.0@id-two"),
    ({"tenant": "tenant-b"}, "tenant-b.payments-1.0.0@id-one"),
]


@pytest.mark.parametrize(("change", "expected"), MOVES)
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


V2_ON_ONE = "tenant-a.payments-2.0.0@id-one"
V2 = {**START, "api": ("Payments", "2.0.0")}


@pytest.mark.parametrize("action", ["update", "resume", "timer", "retry", "missing"])
async def test_regression_late_removal_does_not_stop_the_new_version(control_plane, action):
    """The gateway removes the old version later, and the route of the new one with it."""
    control_plane.slow_gateway = True
    status = {"gatewayResourceId": V1_ON_ONE}
    old, new = body(**START), body(**V2)
    if action == "update":
        await update(old, new, status)
    elif action == "timer":
        gateway_binding._refused.add("b1")
        await call("timer", new, status)
    elif action == "retry":  # the old one is deleted, and the operator stops before its status
        control_plane.deployments[V1_ON_ONE]["sync_status"] = "deleting"
        await update(old, new, status)
    else:
        status["syncStatus"] = "error" if action == "resume" else "synced"
        if action == "missing":
            gateway_binding._leaving["b1"] = {V1_ON_ONE}
            control_plane.deployments.clear()
            control_plane.served.clear()
        await call("resume", new, status)
    assert status["gatewayResourceId"] == V2_ON_ONE
    if action != "missing":
        assert (status["syncStatus"], status["leavingDeployments"]) == ("syncing", [V1_ON_ONE])
        sent = control_plane.calls.count(f"POST /v1/admin/deployments/{V2_ON_ONE}/sync")
        await call("timer", new, status)  # still there: nothing is sent
        assert control_plane.calls.count(f"POST /v1/admin/deployments/{V2_ON_ONE}/sync") == sent
        assert status["syncStatus"] == "syncing"
        control_plane.drop_deleted()
        assert control_plane.served == {}
    await call("timer", new, status)
    assert control_plane.served == {"tenant-a.payments@id-one": V2_ON_ONE}
    assert status["syncStatus"] == "synced"
    assert not status.get("leavingDeployments")


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("then", ["delete", "move"])
async def test_regression_removal_by_another_binding(control_plane, then, restart):
    """Two bindings share a version: one takes the next, then the other leaves the first."""
    control_plane.slow_gateway = True
    control_plane.deployments.clear()
    first, second, apart = {}, {}, {}
    start, elsewhere = body(**START), body(**{**START, "gateway": "two"})
    await call("create", start, first, "b1")
    await call("create", start, second, "b2")
    await call("create", elsewhere, apart, "b3")
    await update(start, body(**V2), first, "b1")
    if restart:
        for known in (gateway_binding._held, gateway_binding._leaving, gateway_binding._routes):
            known.clear()
        await call("resume", body(**V2), first, "b1")
        await call("resume", start, second, "b2")
        await call("resume", elsewhere, apart, "b3")
    if then == "delete":
        await call("delete", start, second, "b2")
    else:
        await update(start, elsewhere, second, "b2")
    control_plane.drop_deleted()
    control_plane.calls.clear()
    await call("timer", body(**V2), first, "b1")
    await call("timer", elsewhere, apart, "b3")  # another gateway: nothing to send
    assert control_plane.served["tenant-a.payments@id-one"] == V2_ON_ONE
    assert [one for one in control_plane.calls if one.startswith("POST")] == [
        f"POST /v1/admin/deployments/{V2_ON_ONE}/sync"
    ]


async def test_regression_new_binding_during_the_removal_of_another_version(control_plane):
    control_plane.slow_gateway = True
    control_plane.deployments.clear()
    first, second = {}, {}
    await call("create", body(**START), first, "b1")
    await call("delete", body(**START), first, "b1")
    await call("create", body(**V2), second, "b2")
    assert second["leavingDeployments"] == [V1_ON_ONE]
    control_plane.drop_deleted()
    await call("timer", body(**V2), second, "b2")
    assert control_plane.served == {"tenant-a.payments@id-one": V2_ON_ONE}
    assert second["leavingDeployments"] == []


async def test_regression_removal_on_another_gateway_does_not_hold_back_a_move(control_plane):
    """The first gateway never confirms: the next version still gets its route back."""
    control_plane.slow_gateway = True
    control_plane.deployments.clear()
    status, two = {}, {**START, "gateway": "two"}
    await call("create", body(**START), status)
    await update(body(**START), body(**two), status)
    assert status["syncStatus"] == "synced"
    await update(body(**two), body(**{**two, "api": ("Payments", "2.0.0")}), status)
    stuck = control_plane.deployments.pop(V1_ON_ONE)
    control_plane.drop_deleted()
    control_plane.deployments[V1_ON_ONE] = stuck
    await call("timer", body(**{**two, "api": ("Payments", "2.0.0")}), status)
    expected = "tenant-a.payments-2.0.0@id-two"
    assert control_plane.served["tenant-a.payments@id-two"] == expected
    assert (status["syncStatus"], status["leavingDeployments"]) == ("synced", [])


@pytest.mark.parametrize("action", ["timer", "resume", "update"])
async def test_regression_ambiguous_reference_is_not_settled_by_a_retry(control_plane, action):
    """Two tenants have the API, then one: nobody said that the binding is for it."""
    control_plane.deployments.clear()
    status, binding = {}, body(**{**START, "tenant": None})
    with pytest.raises(kopf.PermanentError, match="several APIs"):
        await call("create", binding, status)
    control_plane.apis = [api for api in control_plane.apis if api["tenant_id"] == "tenant-b"]
    if action == "timer":  # does not raise
        await call("timer", binding, status)
    else:  # the update changes the policies only
        changed = body(**{**START, "tenant": None}, policies=[{"name": "limit"}])
        with pytest.raises(kopf.PermanentError, match="set the label"):
            await call(action, changed if action == "update" else binding, status, old=binding)
    assert control_plane.deployments == {}
    assert status["syncStatus"] == "error"


async def test_regression_late_removal_after_a_restart(control_plane):
    control_plane.slow_gateway = True
    status = {"gatewayResourceId": V1_ON_ONE}
    await update(body(**START), body(**V2), status)
    gateway_binding._held.clear()
    gateway_binding._leaving.clear()
    control_plane.drop_deleted()
    await call("resume", body(**V2), status)
    control_plane.failures = ["/sync"]
    await call("timer", body(**V2), status)
    assert status["leavingDeployments"] == [V1_ON_ONE]
    await call("timer", body(**V2), status)
    assert control_plane.served == {"tenant-a.payments@id-one": V2_ON_ONE}
    assert status["leavingDeployments"] == []


async def test_regression_other_change_does_not_wait_for_a_removal(control_plane):
    control_plane.slow_gateway = True
    status = {"gatewayResourceId": V1_ON_ONE}
    await update(body(**START), body(**V2), status)
    control_plane.calls.clear()
    await update(body(**V2), body(**V2, policies=[{"name": "limit"}]), status)
    assert f"POST /v1/admin/deployments/{V2_ON_ONE}/sync" in control_plane.calls
    assert status["leavingDeployments"] == [V1_ON_ONE]


async def test_regression_move_back_before_the_removal(control_plane):
    control_plane.slow_gateway = True
    status = {"gatewayResourceId": V1_ON_ONE}
    await update(body(**START), body(**V2), status)
    await update(body(**V2), body(**START), status)
    assert status["leavingDeployments"] == [V2_ON_ONE]
    control_plane.drop_deleted()
    await call("timer", body(**START), status)
    assert control_plane.served == {"tenant-a.payments@id-one": V1_ON_ONE}
    assert status["syncStatus"] == "synced"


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


async def test_regression_refused_reference_is_tried_again(control_plane):
    status = {"gatewayResourceId": V1_ON_ONE}
    later = body(**{**START, "api": ("Payouts", "1.0.0")})
    with pytest.raises(kopf.PermanentError):
        await update(body(**START), later, status)
    await call("timer", later, status)
    assert (status["syncStatus"], status["syncError"]) == ("error", "API not found in catalog")

    expected = control_plane.add_api("tenant-a", "Payouts") + "@id-one"
    await call("timer", later, status)
    assert (status["syncStatus"], status["syncError"]) == ("synced", "")
    assert status["gatewayResourceId"] == expected
    assert list(control_plane.deployments) == [expected]


@pytest.mark.parametrize("sync_status", ["synced", "deleting"])
@pytest.mark.parametrize(("change", "expected"), MOVES)
async def test_regression_refused_reference_is_tried_again_after_a_restart(
    control_plane, change, expected, sync_status
):
    control_plane.deployments[V1_ON_ONE]["sync_status"] = sync_status
    status = {"gatewayResourceId": V1_ON_ONE, "syncStatus": "error"}
    await call("resume", body(**{**START, **change}), status)
    assert list(control_plane.deployments) == [expected]
    assert status["gatewayResourceId"] == expected


async def test_regression_retry_takes_the_configuration_of_the_catalog(control_plane):
    """Nobody removes the deployment: it is asked for again, because a sync does not update it."""
    status = {"gatewayResourceId": V1_ON_ONE, "syncStatus": "error"}
    await call("resume", body(**START), status)
    assert control_plane.deployments[V1_ON_ONE]["desired_state"]["tenant_id"] == "tenant-a"


@pytest.mark.parametrize("version", ["1.0.0", None])
@pytest.mark.parametrize("action", ["resume", "timer", "update"])
async def test_regression_retry_does_not_cancel_a_removal(control_plane, action, version):
    """An administrator removes the deployment of a binding in error, with the same references."""
    control_plane.slow_gateway = True
    control_plane.apis = [api for api in control_plane.apis if api["version"] == "1.0.0"]
    control_plane.deployments[V1_ON_ONE]["sync_status"] = "deleting"
    status = {"gatewayResourceId": V1_ON_ONE, "syncStatus": "error"}
    if action != "resume":
        gateway_binding._refused.add("b1")
    start = {**START, "api": ("Payments", version)}
    binding = body(**start, policies=[{"name": "limit"}])  # the update changes the policies only
    await call(action, binding, status, old=body(**start))
    assert (status["gatewayResourceId"], status["syncStatus"]) == (V1_ON_ONE, "deleting")
    # Another sync would make the API ignore the answer of the gateway to the first request.
    assert [one for one in control_plane.calls if not one.startswith("GET")] == []
    control_plane.drop_deleted()
    await call("timer", binding, status)
    assert control_plane.deployments == {}


@pytest.mark.parametrize("api", [("Payments", "3.0.0"), ("Cards", "1.0.0")])
async def test_regression_retry_deploys_an_entry_that_changed(control_plane, api):
    """The same entry takes the asked version or name while somebody removes the former one."""
    status, later = {"gatewayResourceId": V1_ON_ONE}, body(**{**START, "api": api})
    with pytest.raises(kopf.PermanentError):
        await update(body(**START), later, status)
    control_plane.deployments[V1_ON_ONE]["sync_status"] = "deleting"
    control_plane.apis[0].update(api_name=api[0], version=api[1])
    await call("timer", later, status)
    deployed = control_plane.deployments[V1_ON_ONE]["desired_state"]
    assert (deployed["api_name"], deployed["version"]) == api
    assert status["syncStatus"] == "synced"


@pytest.mark.parametrize("failure", ["DELETE", "/sync"])
@pytest.mark.parametrize("restart", [False, True])
async def test_regression_move_tried_again_does_not_cancel_a_removal(
    control_plane, failure, restarted_operator, restart
):
    """An administrator removes the new deployment before kopf runs the failed update again."""
    control_plane.slow_gateway = True
    status, on_two = {}, "tenant-a.payments-1.0.0@id-two"
    old, new = body(**START), body(**{**START, "gateway": "two"})
    await call("create", old, status)
    control_plane.failures = [failure]
    with pytest.raises(kopf.TemporaryError):
        await update(old, new, status)
    control_plane.deployments[on_two]["sync_status"] = "deleting"
    if restart:
        restarted_operator()
        await call("resume", new, status)
    else:
        await update(old, new, status)
    assert {one["sync_status"] for one in control_plane.deployments.values()} == {"deleting"}
    assert (status["gatewayResourceId"], status["syncStatus"]) == (on_two, "deleting")
    control_plane.drop_deleted()
    await call("timer", new, status)
    assert control_plane.deployments == {}


@pytest.mark.parametrize("action", ["timer", "resume"])
async def test_regression_move_back_after_a_removal_without_an_answer(control_plane, action):
    """The API removes the old deployment, but the answer to this request of a move was lost."""
    control_plane.slow_gateway = True
    status = {"gatewayResourceId": V1_ON_ONE}
    first, second = body(**START), body(**{**START, "gateway": "two"})
    control_plane.failures = ["DELETE"]
    with pytest.raises(kopf.TemporaryError):
        await update(first, second, status)
    control_plane.deployments[V1_ON_ONE]["sync_status"] = "deleting"
    if action == "resume":
        gateway_binding._held.clear()
        gateway_binding._leaving.clear()
    await call(action, first, status)  # kopf sees no change: the references are the first ones
    assert control_plane.deployments[V1_ON_ONE]["sync_status"] == "synced"
    assert (status["gatewayResourceId"], status["syncStatus"]) == (V1_ON_ONE, "synced")


@pytest.mark.parametrize("then", ["other reference", "first reference", "delete"])
async def test_regression_interrupted_move_leaves_no_deployment(control_plane, then):
    status = {"gatewayResourceId": V1_ON_ONE}
    first, second = body(**START), body(**{**START, "gateway": "two"})
    control_plane.failures = ["DELETE"]
    with pytest.raises(kopf.TemporaryError):
        await update(first, second, status)
    if then == "delete":
        await call("delete", second, status)
        assert control_plane.deployments == {}
    elif then == "first reference":  # kopf sees no change and only runs the timer
        await call("timer", first, status)
        assert list(control_plane.deployments) == [V1_ON_ONE]
    else:
        await update(first, body(**{**START, "api": ("Refunds", "1.0.0")}), status)
        assert list(control_plane.deployments) == ["tenant-a.refunds-1.0.0@id-one"]


async def test_regression_shared_deployment_stays_until_its_last_binding(control_plane):
    first, second = {"gatewayResourceId": V1_ON_ONE}, {"gatewayResourceId": V1_ON_ONE}
    start, moved = body(**START), body(**{**START, "gateway": "two"})
    await asyncio.gather(call("resume", start, first, "b1"), call("resume", start, second, "b2"))

    await update(start, moved, first, "b1")
    assert V1_ON_ONE in control_plane.deployments
    await call("delete", start, second, "b2")
    assert list(control_plane.deployments) == ["tenant-a.payments-1.0.0@id-two"]


@pytest.mark.parametrize("same", [True, False])
async def test_regression_bindings_that_move_together(control_plane, same):
    """Two bindings leave one deployment for another, or exchange their deployments."""
    one, two = body(**START), body(**{**START, "gateway": "two"})
    first, second = {}, {}
    await call("create", one, first, "b1")
    await call("create", one if same else two, second, "b2")
    await asyncio.gather(
        update(one, two, first, "b1"),
        update(one, two, second, "b2") if same else update(two, one, second, "b2"),
    )
    held = {first["gatewayResourceId"], second["gatewayResourceId"]}
    assert set(control_plane.deployments) == held
    assert len(held) == (1 if same else 2)


async def test_regression_new_binding_waits_for_the_end_of_a_move(control_plane, monkeypatch):
    first, second, created = {"gatewayResourceId": V1_ON_ONE}, {}, []
    delete = gateway_binding.cp_client.delete_deployment

    async def slow_delete(deployment_id):
        created.append(asyncio.create_task(call("create", body(**START), second, "b2")))
        await asyncio.sleep(0.05)
        await delete(deployment_id)

    monkeypatch.setattr(gateway_binding.cp_client, "delete_deployment", slow_delete)
    await update(body(**START), body(**{**START, "gateway": "two"}), first, "b1")
    await created[0]
    assert second["gatewayResourceId"] == V1_ON_ONE
    assert V1_ON_ONE in control_plane.deployments


async def test_regression_deleted_binding_does_not_hold_its_deployment(control_plane):
    first, second = {"gatewayResourceId": V1_ON_ONE}, {"gatewayResourceId": V1_ON_ONE}
    await call("resume", body(**START), first, "b1")
    await call("delete", body(**START), second, "b2")
    # kopf fills the index once more before the object is gone.
    end = {"deletionTimestamp": "2026-01-01T00:00:00Z"}
    await gateway_binding.gwb_deployments(uid="b2", status=second, meta=end)
    assert V1_ON_ONE in control_plane.deployments
    await call("delete", body(**START), first, "b1")
    assert control_plane.deployments == {}


async def test_regression_policy_change_does_not_hide_a_refused_reference(control_plane):
    status = {"gatewayResourceId": V1_ON_ONE}
    typo = {**START, "api": ("Paymets", "1.0.0")}
    with pytest.raises(kopf.PermanentError):
        await update(body(**START), body(**typo), status)
    with pytest.raises(kopf.PermanentError):
        await update(body(**typo), body(**typo, policies=[{"name": "limit"}]), status)
    assert status["syncStatus"] == "error"


async def test_regression_corrected_reference_deploys_for_the_first_time(control_plane):
    control_plane.deployments.clear()
    status = {}
    await update(body(**{**START, "api": ("Paymets", "1.0.0")}), body(**START), status)
    assert status["gatewayResourceId"] == V1_ON_ONE


async def test_other_changes_only_sync(control_plane):
    status = {"gatewayResourceId": V1_ON_ONE}
    await update(body(**START), body(**START, policies=[{"name": "limit"}]), status)
    assert control_plane.calls == [f"POST /v1/admin/deployments/{V1_ON_ONE}/sync"]


@pytest.mark.parametrize("action", ["resume", "timer", "update"])
async def test_regression_retry_stays_in_the_tenant_of_the_deployment(control_plane, action):
    """The API left the catalog, and another tenant has the only one with its name."""
    binding = body(**{**START, "tenant": None})
    status = {"gatewayResourceId": V1_ON_ONE, "syncStatus": "error"}
    control_plane.deployments[V1_ON_ONE]["desired_state"] = {"tenant_id": "tenant-a"}
    control_plane.apis = [api for api in control_plane.apis if api["tenant_id"] == "tenant-b"]
    gateway_binding._refused.add("b1")
    old = body(**{**START, "tenant": None, "gateway": "two"})
    if action == "timer":  # does not raise
        await call(action, binding, status)
    else:
        with pytest.raises(kopf.PermanentError):
            await call(action, binding, status, old=old)
    assert list(control_plane.deployments) == [V1_ON_ONE]
    assert status["gatewayResourceId"] == V1_ON_ONE
    assert (status["syncStatus"], status["syncError"]) == ("error", "API not found in catalog")


async def test_regression_unknown_tenant_is_not_guessed(control_plane):
    status = {"gatewayResourceId": V1_ON_ONE, "syncStatus": "error"}
    with pytest.raises(kopf.PermanentError, match="set the label"):
        await call("resume", body(**{**START, "tenant": None}), status)
    assert list(control_plane.deployments) == [V1_ON_ONE]


@pytest.mark.parametrize("action", ["update", "resume"])
async def test_regression_missing_deployment_does_not_open_the_other_tenants(control_plane, action):
    """The deployment is gone, and only another tenant has an API with this name."""
    control_plane.deployments.clear()
    control_plane.apis = [api for api in control_plane.apis if api["tenant_id"] == "tenant-b"]
    status = {"gatewayResourceId": V1_ON_ONE, "syncStatus": "synced"}
    old, new = body(**{**START, "tenant": None}), body(
        **{**START, "tenant": None, "gateway": "two"}
    )
    with pytest.raises(kopf.PermanentError, match="set the label"):
        await call(action, new, status, old=old)
    await call("timer", new, status)  # does not raise
    assert control_plane.deployments == {}
    assert status["syncStatus"] == "error"


@pytest.mark.parametrize("action", ["resume", "timer", "delete"])
async def test_regression_abandon_move_after_restart(control_plane, restarted_operator, action):
    first, second = body(**START), body(**{**START, "gateway": "two"})
    status = {}
    await call("create", first, status)
    control_plane.failures = ["DELETE"]
    with pytest.raises(kopf.TemporaryError):
        # Simulate a crash before kopf writes even the error status.
        await call("update", second, status, old=first, lose_patch=True)
    assert len(control_plane.served) == 2

    restarted_operator()
    await call(action, first, status)
    expected = {} if action == "delete" else {"tenant-a.payments@id-one": V1_ON_ONE}
    assert control_plane.served == expected
    assert set(control_plane.deployments) == set(expected.values())
    if action != "delete":
        assert not status.get("actualState", {}).get("heldDeployments")


@pytest.mark.parametrize("action", ["delete", "move"])
async def test_regression_restart_before_shared_route_timer(
    control_plane, restarted_operator, action
):
    control_plane.slow_gateway = True
    old, active = body(**START), body(**V2)
    first, second, third = {}, {}, {}
    await call("create", old, first, "b1")
    await call("create", active, second, "b2")
    await call("create", active, third, "b3")
    if action == "delete":
        await call("delete", old, first, "b1")
    else:
        await update(old, body(**{**START, "gateway": "two"}), first)
    restarted_operator()
    control_plane.drop_deleted()
    assert "tenant-a.payments@id-one" not in control_plane.served
    for uid, status in (("b2", second), ("b3", third)):
        assert status["leavingDeployments"] == [V1_ON_ONE]
        await call("resume", active, status, uid)
        await call("timer", active, status, uid)
        assert status["leavingDeployments"] == []
    assert control_plane.served["tenant-a.payments@id-one"] == V2_ON_ONE
    assert control_plane.calls.count(f"POST /v1/admin/deployments/{V2_ON_ONE}/sync") == 2


@pytest.mark.parametrize("peer", [False, True])
async def test_regression_no_release_without_durable_status(control_plane, monkeypatch, peer):
    first, second = {}, {}
    old, new = body(**START), body(**V2)
    await call("create", old, first)
    if peer:
        await call("create", new, second, "b2")

    async def pruned(*, payload, **kwargs):
        # A successful PATCH alone is insufficient if the CRD discards the field.
        return {"metadata": payload["metadata"], "status": {}}

    with monkeypatch.context() as context:
        context.setattr(api, "patch", pruned)
        with pytest.raises(kopf.TemporaryError, match="not retained"):
            if peer:
                await call("delete", old, first)
            else:
                await update(old, new, first)
    assert not any(request.startswith("DELETE") for request in control_plane.calls)
    if peer:
        await call("delete", old, first)
        assert second["leavingDeployments"] == [V1_ON_ONE]
    else:
        await update(old, new, first)
    assert set(control_plane.deployments) == {V2_ON_ONE}
