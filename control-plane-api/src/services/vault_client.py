"""HashiCorp Vault Client for External MCP Server Credentials.

Provides secure storage and retrieval of credentials for external MCP servers.
Uses Kubernetes authentication in cluster, token auth for development.

Required credential reads and seal checks must succeed before callers proceed.
"""

import asyncio
import logging
import os
from collections.abc import Callable, Coroutine
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from functools import partial, wraps
from typing import Any, Concatenate, ParamSpec, TypeVar, cast

import hvac
from hvac.exceptions import InvalidPath, VaultError

from src.config import settings

logger = logging.getLogger(__name__)
KUBERNETES_JWT_PATH = "/var/run/secrets/kubernetes.io/serviceaccount/token"
MAX_VAULT_THREADS = 8  # Below the 10 connections that a requests session keeps open.
P = ParamSpec("P")
T = TypeVar("T")
_vault_request: ContextVar[bool] = ContextVar("vault_request", default=False)
for _name in ("connectionpool", "connection", "poolmanager", "util.retry"):  # These loggers emit request paths.
    logging.getLogger(f"urllib3.{_name}").addFilter(lambda _record: not _vault_request.get())


class _PrivateAdapter(hvac.adapters.JSONAdapter):  # Flags Vault requests so the filter above drops transport records.
    def request(self, *args: Any, **kwargs: Any) -> Any:
        context = copy_context()
        context.run(_vault_request.set, True)
        return context.run(super().request, *args, **kwargs)


class VaultUnavailableError(Exception):
    """Raised when Vault is disabled or unreachable."""


class VaultSealedException(VaultError):
    """Raised when Vault is sealed and cannot serve requests."""

    def __init__(self) -> None:
        super().__init__("Vault is sealed — credentials unavailable. Check auto-unseal or unseal manually.")


def _off_event_loop(
    method: Callable[Concatenate["VaultClient", P], T],
) -> Callable[Concatenate["VaultClient", P], Coroutine[Any, Any, T]]:
    """Make a blocking VaultClient method awaitable: it runs in one of the client's own threads.

    hvac is synchronous, so a direct call stops the event loop until Vault answers or the timeout ends.
    A silent Vault would fill the default pool of asyncio.to_thread, which also resolves host names.
    When the caller is cancelled, a call that has started still runs to its end in its thread.
    """

    @wraps(method)
    async def wrapper(self: "VaultClient", *args: P.args, **kwargs: P.kwargs) -> T:
        call = partial(copy_context().run, method, self, *args, **kwargs)
        return await asyncio.get_running_loop().run_in_executor(self._threads, call)

    return wrapper


class VaultClient:
    """HashiCorp Vault client for external MCP server credentials.

    Stores credentials at: secret/data/external-mcp-servers/{server_id}
    Required seal-status checks fail closed when Vault is unavailable.

    Threads share one hvac client without a lock: once logged in, it does not change, and its requests
    session only changes its cookie jar, which has its own lock. A lock here would add up the timeouts.
    """

    def __init__(
        self,
        vault_addr: str,
        vault_token: str | None = None,
        kubernetes_role: str | None = None,
        mount_point: str = "secret",
        enabled: bool = True,
        timeout: float = 3.0,
    ):
        self.vault_addr = vault_addr
        self.mount_point = mount_point
        self.enabled = enabled
        self.timeout = timeout
        self._client: hvac.Client | None = None
        self._vault_token = vault_token
        self._kubernetes_role = kubernetes_role
        self._available: bool | None = None  # Cached availability after first check
        self._threads = ThreadPoolExecutor(MAX_VAULT_THREADS, thread_name_prefix="vault")

    @property
    def is_available(self) -> bool:
        """Check if Vault is enabled and reachable."""
        if not self.enabled:
            return False
        if self._available is not None:
            return self._available
        self._available = self.health_check()
        return self._available

    def _get_client(self) -> hvac.Client:
        """Get or create authenticated Vault client."""
        if not self.enabled:
            raise VaultUnavailableError("Vault is disabled via VAULT_ENABLED=false")

        client = self._client
        if client is not None and client.is_authenticated():
            return client

        # Kept local until it is logged in, so that no other thread can use or replace it before.
        # Threads may log in at the same time. Each one uses its own client, and the last one is kept.
        client = hvac.Client(url=self.vault_addr, adapter=_PrivateAdapter, timeout=self.timeout)

        # Try Kubernetes auth first (in-cluster)
        if self._kubernetes_role:
            try:
                if os.path.exists(KUBERNETES_JWT_PATH):
                    with open(KUBERNETES_JWT_PATH) as f:
                        jwt_token = f.read()

                    client.auth.kubernetes.login(
                        role=self._kubernetes_role,
                        jwt=jwt_token,
                    )
                    logger.info("Authenticated with Vault using Kubernetes auth")
                    self._client = client
                    return client
            except Exception:
                logger.warning("Kubernetes auth failed, falling back to token")

        # Fall back to token auth (development)
        if self._vault_token:
            client.token = self._vault_token
            if client.is_authenticated():
                logger.info("Authenticated with Vault using token auth")
                self._client = client
                return client

        raise VaultError("Failed to authenticate with Vault")

    def _ensure_unsealed(self) -> None:
        """Check Vault seal status before operations. Raises VaultSealedException if sealed."""
        try:
            client = self._get_client()
            status = client.sys.read_health_status(method="GET")
            if status.get("sealed", True):
                logger.error("Vault is sealed — credential operations will fail")
                raise VaultSealedException()
        except VaultSealedException:
            raise
        except Exception:
            logger.warning("Could not verify Vault seal status; refusing credential operation")
            raise VaultUnavailableError("Secret store is unavailable") from None

    @_off_event_loop
    def store_credential(
        self,
        server_id: str,
        credentials: dict[str, Any],
    ) -> str | None:
        """Store credentials for an external MCP server.

        Returns the Vault path if stored, None if Vault is unavailable.
        """
        if not self.enabled:
            logger.warning("Vault disabled — credentials not stored for server %s", server_id)
            return None

        self._ensure_unsealed()
        client = self._get_client()
        path = f"external-mcp-servers/{server_id}"

        try:
            client.secrets.kv.v2.create_or_update_secret(
                path=path,
                secret=credentials,
                mount_point=self.mount_point,
            )

            full_path = f"{self.mount_point}/data/{path}"
            logger.info(
                "Stored credentials for external MCP server in Vault",
                extra={"server_id": server_id, "path": full_path},
            )
            return full_path

        except VaultError as e:
            logger.error(
                "Failed to store credentials in Vault",
                extra={"server_id": server_id, "error": str(e)},
            )
            raise

    @_off_event_loop
    def retrieve_credential(self, server_id: str) -> dict[str, Any] | None:
        """Retrieve credentials for an external MCP server.

        Returns credentials dict if found, None if not found or Vault unavailable.
        """
        if not self.enabled:
            logger.debug("Vault disabled — cannot retrieve credentials for server %s", server_id)
            return None

        self._ensure_unsealed()
        client = self._get_client()
        path = f"external-mcp-servers/{server_id}"

        try:
            response = client.secrets.kv.v2.read_secret_version(
                path=path,
                mount_point=self.mount_point,
            )

            if response and "data" in response and "data" in response["data"]:
                logger.info(
                    "Retrieved credentials from Vault",
                    extra={"server_id": server_id},
                )
                return cast(dict[str, Any], response["data"]["data"])

            return None

        except InvalidPath:
            logger.warning(
                "Credentials not found in Vault",
                extra={"server_id": server_id},
            )
            return None

        except VaultError as e:
            logger.error(
                "Failed to retrieve credentials from Vault",
                extra={"server_id": server_id, "error": str(e)},
            )
            raise

    @_off_event_loop
    def read_secret(self, path: str) -> dict[str, Any] | None:
        """Read a secret from any KV v2 path.

        Returns the secret data dict if found, None if not found or Vault unavailable.
        Unlike retrieve_credential(), accepts any path (not just external-mcp-servers/).
        """
        if not self.enabled:
            logger.debug("Vault disabled — cannot read secret")
            return None

        self._ensure_unsealed()
        client = self._get_client()

        try:
            response = client.secrets.kv.v2.read_secret_version(
                path=path,
                mount_point=self.mount_point,
            )

            if response and "data" in response and "data" in response["data"]:
                logger.info("Read secret from Vault")
                return cast(dict[str, Any], response["data"]["data"])

            return None

        except InvalidPath:
            logger.warning("Secret not found in Vault")
            return None

        except VaultError:
            logger.error("Failed to read secret from Vault")
            return None

    @_off_event_loop
    def delete_credential(self, server_id: str) -> bool:
        """Delete credentials for an external MCP server.

        Returns True if deleted, False if not found or Vault unavailable.
        """
        if not self.enabled:
            logger.debug("Vault disabled — cannot delete credentials for server %s", server_id)
            return False

        self._ensure_unsealed()
        client = self._get_client()
        path = f"external-mcp-servers/{server_id}"

        try:
            client.secrets.kv.v2.delete_metadata_and_all_versions(
                path=path,
                mount_point=self.mount_point,
            )

            logger.info(
                "Deleted credentials from Vault",
                extra={"server_id": server_id},
            )
            return True

        except InvalidPath:
            logger.warning(
                "Credentials not found for deletion",
                extra={"server_id": server_id},
            )
            return False

        except VaultError as e:
            logger.error(
                "Failed to delete credentials from Vault",
                extra={"server_id": server_id, "error": str(e)},
            )
            raise

    def health_check(self) -> bool:
        """Check if Vault is accessible and authenticated.

        Returns True if healthy, False otherwise. Never raises.
        """
        if not self.enabled:
            return False
        try:
            client = self._get_client()
            status = client.sys.read_health_status(method="GET")
            return status.get("sealed", True) is False
        except Exception:
            return False


# Global client instance
_vault_client: VaultClient | None = None


def get_vault_client() -> VaultClient:
    """Get or create the global Vault client instance.

    Uses settings from config.py (VAULT_ADDR, VAULT_TOKEN, etc.).
    """
    global _vault_client

    if _vault_client is None:
        _vault_client = VaultClient(
            vault_addr=settings.VAULT_ADDR,
            vault_token=settings.VAULT_TOKEN or None,
            kubernetes_role=settings.VAULT_KUBERNETES_ROLE,
            mount_point=settings.VAULT_MOUNT_POINT,
            enabled=settings.VAULT_ENABLED,
            timeout=settings.VAULT_TIMEOUT_SECONDS,
        )

    return _vault_client


async def shutdown_vault_client() -> None:
    """Cleanup Vault client resources."""
    global _vault_client
    _vault_client = None
