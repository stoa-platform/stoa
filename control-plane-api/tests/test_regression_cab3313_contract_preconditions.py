# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""The STOA adapter never overwrites a contract change it has not read (CAB-3313)."""

import json
from collections.abc import Callable

import httpx
import pytest

from src.adapters.stoa.adapter import StoaGatewayAdapter

KEY = "acme:payments"
SPEC = {"name": "payments", "tenant_id": "acme", "version": "2.0.0"}


class Gateway:
    """Applies the gateway's entity tag rules to one contract."""

    def __init__(self, version: str | None = "1.0.0", *, tags: bool = True) -> None:
        self.version = version
        self.tags = tags
        self.revision = 1
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.before_write: Callable[[], None] = lambda: None

    def change(self) -> None:
        self.version = "concurrent"
        self.revision += 1

    def contract(self) -> dict[str, object]:
        # Like the real gateway, the order of the policies varies between writes.
        policies = ["auth-jwt", "rate-limit"]
        return {"version": self.version, "required_policies": policies[:: 1 if self.revision % 2 else -1]}

    def restart(self) -> None:
        """The same contract gets a new tag, as after a restart or on another replica."""
        self.revision += 1

    def __call__(self, request: httpx.Request) -> httpx.Response:
        conditions = {k: v for k, v in request.headers.items() if k in ("if-match", "if-none-match")}
        self.requests.append((request.method, conditions))
        if request.method == "GET":
            assert request.url.path == f"/admin/contracts/{KEY}"
            if self.version is None:
                return httpx.Response(404)
            return httpx.Response(
                200, json=self.contract(), headers={"ETag": f'"{self.revision}"'} if self.tags else {}
            )
        self.before_write()
        wanted = conditions.get("if-match")
        if wanted and (self.version is None or wanted != f'"{self.revision}"'):
            return httpx.Response(412)
        if "if-none-match" in conditions and self.version is not None:
            return httpx.Response(412)
        self.revision += 1
        if request.method == "DELETE":
            self.version = None
            return httpx.Response(204)
        self.version = json.loads(request.content)["version"]
        return httpx.Response(200, json={"name": "payments"})


def _once(action: Callable[[], None]) -> Callable[[], None]:
    actions = iter([action])
    return lambda: next(actions, lambda: None)()


def _adapter(handler: Callable[[httpx.Request], httpx.Response]) -> StoaGatewayAdapter:
    adapter = StoaGatewayAdapter({"base_url": "http://gateway.test"})
    adapter._client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://gateway.test")
    return adapter


@pytest.mark.asyncio
async def test_regression_cab3313_replacement_and_deletion_send_the_tag_read() -> None:
    gateway = Gateway()
    adapter = _adapter(gateway)
    assert (await adapter.deploy_contract(SPEC)).success
    assert gateway.version == "2.0.0"
    assert (await adapter.delete_contract(KEY)).success
    assert gateway.version is None
    assert gateway.requests == [
        ("GET", {}),
        ("POST", {"if-match": '"1"'}),
        ("GET", {}),
        ("DELETE", {"if-match": '"2"'}),
    ]


@pytest.mark.asyncio
async def test_regression_cab3313_creation_never_replaces() -> None:
    gateway = Gateway(version=None)
    assert (await _adapter(gateway).deploy_contract(SPEC)).success
    assert gateway.requests == [("GET", {}), ("POST", {"if-none-match": "*"})]


@pytest.mark.asyncio
async def test_regression_cab3313_missing_contract_is_already_deleted() -> None:
    gateway = Gateway(version=None)
    assert (await _adapter(gateway).delete_contract(KEY)).success
    assert gateway.requests == [("GET", {})]


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["deploy_contract", "delete_contract"])
async def test_regression_cab3313_concurrent_change_is_kept(operation: str) -> None:
    gateway = Gateway()
    gateway.before_write = _once(gateway.change)
    result = await getattr(_adapter(gateway), operation)(SPEC if operation == "deploy_contract" else KEY)
    assert not result.success
    assert "HTTP 412, the contract changed on the gateway" in result.error
    assert gateway.version == "concurrent"
    assert [method for method, _ in gateway.requests].count("GET") == 2
    assert len(gateway.requests) == 3


@pytest.mark.asyncio
async def test_regression_cab3313_concurrent_creation_is_kept() -> None:
    gateway = Gateway(version=None)
    gateway.before_write = _once(gateway.change)
    result = await _adapter(gateway).deploy_contract(SPEC)
    assert not result.success
    assert gateway.version == "concurrent"


@pytest.mark.asyncio
@pytest.mark.parametrize(("operation", "final"), [("deploy_contract", "2.0.0"), ("delete_contract", None)])
async def test_regression_cab3313_new_tag_on_the_same_contract_is_retried(operation: str, final: str | None) -> None:
    gateway = Gateway()
    gateway.before_write = _once(gateway.restart)
    result = await getattr(_adapter(gateway), operation)(SPEC if operation == "deploy_contract" else KEY)
    assert result.success, result.error
    assert gateway.version == final
    assert [conditions for method, conditions in gateway.requests if method != "GET"] == [
        {"if-match": '"1"'},
        {"if-match": '"2"'},
    ]


@pytest.mark.asyncio
async def test_regression_cab3313_retry_happens_once() -> None:
    gateway = Gateway()
    gateway.before_write = gateway.restart
    result = await _adapter(gateway).deploy_contract(SPEC)
    assert not result.success
    assert gateway.version == "1.0.0"
    assert len(gateway.requests) == 4


@pytest.mark.asyncio
async def test_regression_cab3313_deletion_accepts_a_contract_already_gone() -> None:
    gateway = Gateway()

    def deleted_by_someone_else() -> None:
        gateway.version = None

    gateway.before_write = deleted_by_someone_else
    assert (await _adapter(gateway).delete_contract(KEY)).success


@pytest.mark.asyncio
async def test_regression_cab3313_precondition_required_is_reported() -> None:
    result = await _adapter(lambda request: httpx.Response(200 if request.method == "GET" else 428)).delete_contract(
        KEY
    )
    assert not result.success
    assert "HTTP 428" in result.error


@pytest.mark.asyncio
async def test_regression_cab3313_gateway_without_tags_still_accepts_writes() -> None:
    gateway = Gateway(tags=False)
    assert (await _adapter(gateway).deploy_contract(SPEC)).success
    assert gateway.requests == [("GET", {}), ("POST", {})]


@pytest.mark.asyncio
async def test_regression_cab3313_failed_read_writes_nothing() -> None:
    methods: list[str] = []

    def failing(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        return httpx.Response(503)

    result = await _adapter(failing).deploy_contract(SPEC)
    assert not result.success
    assert "HTTP 503" in result.error
    assert methods == ["GET"]
