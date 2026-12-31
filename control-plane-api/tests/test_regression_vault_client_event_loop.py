"""A secrets store that stops answering must not stop the API.

VaultClient called the synchronous hvac library from its async methods, so the
event loop served nothing else until each call timed out. These tests run the
real client and the real transport against local sockets.
"""

import asyncio
import json
import socket
import threading
import time
from collections.abc import Awaitable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.routers import mcp_connectors
from src.schemas.mcp_connector import AuthorizeRequest
from src.services import connector_oauth, credential_resolver, vault_client as vault_module
from src.services.credential_resolver import CredentialResolutionError, resolve_gateway_auth_config
from src.services.vault_client import VaultClient, VaultUnavailableError

TIMEOUT = 1.0  # Client timeout, so also the shortest stall of a blocking call.
MAX_STALL = 0.5


@pytest.fixture
def silent_vault(monkeypatch: pytest.MonkeyPatch) -> Iterator[VaultClient]:
    """The real client in front of a socket that accepts connections and never answers."""
    with socket.create_server(("localhost", 0), backlog=64) as server:
        url = f"http://localhost:{server.getsockname()[1]}"
        vault = VaultClient(url, vault_token="t", timeout=TIMEOUT)  # noqa: S106
        for module in (credential_resolver, connector_oauth, mcp_connectors):
            monkeypatch.setattr(module, "get_vault_client", lambda: vault)
        yield vault


async def _longest_stall(operation: Awaitable[object]) -> tuple[float, object]:
    """Run the operation. Return the longest time another task had to wait, and the result or the error."""
    beats = [time.monotonic()]

    async def heartbeat() -> None:
        while True:
            await asyncio.sleep(0.01)
            beats.append(time.monotonic())

    task = asyncio.create_task(heartbeat())
    [result] = await asyncio.gather(operation, return_exceptions=True)
    task.cancel()
    beats.append(time.monotonic())
    return max(after - before for before, after in pairwise(beats)), result


@pytest.mark.parametrize("method", ["store_credential", "retrieve_credential", "read_secret", "delete_credential"])
async def test_regression_vault_client_keeps_event_loop_free(silent_vault: VaultClient, method: str):
    args = ("srv", {"api_key": "k"}) if method == "store_credential" else ("srv",)
    stall, error = await _longest_stall(getattr(silent_vault, method)(*args))
    assert isinstance(error, VaultUnavailableError)
    assert stall < MAX_STALL


async def test_regression_vault_client_connector_authorize_keeps_event_loop_free(silent_vault, monkeypatch):
    repo = MagicMock(get_by_slug=AsyncMock(return_value=MagicMock(enabled=True)))
    service = MagicMock(initiate_authorize=AsyncMock(return_value=("https://provider.example.test", "state")))
    monkeypatch.setattr(mcp_connectors, "ConnectorTemplateRepository", lambda _db: repo)
    monkeypatch.setattr(mcp_connectors, "_build_oauth_service", lambda _db: service)
    request = AuthorizeRequest(client_id="id", client_secret="s")  # noqa: S106
    user, db = MagicMock(roles=["cpi-admin"]), AsyncMock(add=MagicMock())
    stall, response = await _longest_stall(mcp_connectors.authorize_connector("linear", request, user, db))
    assert response.state == "state"  # A failed write is logged and does not stop the flow.
    assert stall < MAX_STALL


async def test_regression_vault_client_connector_callback_keeps_event_loop_free(silent_vault, monkeypatch):
    template = MagicMock(slug="unset-provider", oauth_client_id=None)
    expiry = (datetime.now(UTC) + timedelta(minutes=5)).replace(tzinfo=None)
    pending = MagicMock(client_secret="pending", expires_at=expiry)  # noqa: S106
    sessions = MagicMock(get_by_state=AsyncMock(return_value=pending), delete=AsyncMock())
    templates = MagicMock(get_by_id=AsyncMock(return_value=template))
    service = connector_oauth.ConnectorOAuthService(templates, sessions, MagicMock(), MagicMock())
    exchange = AsyncMock(side_effect=ConnectionError("stop after the credentials"))
    monkeypatch.setattr(service, "_exchange_code_for_tokens", exchange)
    stall, error = await _longest_stall(service.handle_callback("code", "state"))
    assert isinstance(error, ConnectionError)
    assert exchange.call_args.kwargs["client_secret"] == "pending"
    assert stall < MAX_STALL


async def test_regression_vault_client_waits_for_all_gateways_at_once(silent_vault):
    started = time.monotonic()
    reads = [resolve_gateway_auth_config({"vault_path": f"gateways/{n}"}) for n in range(4)]
    stall, errors = await _longest_stall(asyncio.gather(*reads, return_exceptions=True))
    assert [type(error) for error in errors] == [CredentialResolutionError] * 4
    assert stall < MAX_STALL
    assert time.monotonic() - started < 2 * TIMEOUT


async def test_regression_vault_client_read_obeys_caller_deadline(silent_vault):
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.1):
            await silent_vault.read_secret("gateways/gw")
    assert time.monotonic() - started < MAX_STALL


async def test_regression_vault_client_leaves_default_threads_free(silent_vault):
    """The default pool also resolves host names for every other outgoing connection."""
    reads = [asyncio.create_task(silent_vault.read_secret("gateways/gw")) for _ in range(64)]
    await asyncio.sleep(0.05)
    started = time.monotonic()
    await asyncio.to_thread(lambda: None)
    waited = time.monotonic() - started
    for read in reads:
        read.cancel()
    await asyncio.gather(*reads, return_exceptions=True)
    assert waited < MAX_STALL


class _Vault(ThreadingHTTPServer):
    """The part of the Vault API that the client uses. Every read needs a token from a login."""

    daemon_threads = True
    request_queue_size = 64
    logins = 0

    def __init__(self) -> None:
        super().__init__(("localhost", 0), _VaultHandler)
        self.first_login, self.second_login, self.first_client_ready = (threading.Event() for _ in range(3))


class _VaultHandler(BaseHTTPRequestHandler):
    server: _Vault
    protocol_version = "HTTP/1.1"  # Keep connections open, as Vault does.

    def log_message(self, *_: object) -> None:
        """Keep the test output clean."""

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.logins += 1
        first = self.server.logins == 1
        # The first login ends while the second one is pending.
        (self.server.first_login if first else self.server.second_login).set()
        (self.server.second_login if first else self.server.first_client_ready).wait(5)
        self._answer(200, {"auth": {"client_token": "token-1" if first else "token-2"}})

    def do_GET(self) -> None:
        if self.path == "/v1/sys/health" or self.headers.get("X-Vault-Token"):
            self._answer(200, {"sealed": False, "data": {"data": {"path": self.path}}})
        else:
            self._answer(403, {"errors": ["permission denied"]})

    def _answer(self, status: int, body: dict) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


async def test_regression_vault_client_shared_between_threads(monkeypatch, tmp_path):
    """No thread gets a client that another thread is still logging in, or the answer to another read."""
    monkeypatch.delenv("VAULT_TOKEN", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))  # hvac also reads a token file there.
    jwt = tmp_path / "jwt"
    jwt.write_text("service-account")
    monkeypatch.setattr(vault_module, "KUBERNETES_JWT_PATH", str(jwt))
    with _Vault() as server, ThreadPoolExecutor(2) as threads:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        vault = VaultClient(f"http://localhost:{server.server_port}", kubernetes_role="api", timeout=10)
        first = threads.submit(lambda: vault._get_client().token)
        assert server.first_login.wait(5)
        second = threads.submit(lambda: vault._get_client().token)
        assert first.result() == "token-1"
        server.first_client_ready.set()
        assert second.result() == "token-2"

        secrets = await asyncio.gather(*(vault.read_secret(f"gateways/{n}") for n in range(40)))
        assert secrets == [{"path": f"/v1/secret/data/gateways/{n}"} for n in range(40)]
        server.shutdown()
