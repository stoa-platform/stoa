"""Guard for server-side requests to user-supplied URLs (SSRF).

The control plane runs next to internal services (Vault, Keycloak, the
Kubernetes API, cloud metadata endpoints). A URL taken from a request body
must only reach public http(s) addresses, on every hop, redirects included.

Use pin_outbound_request with a direct, single-request client to prevent
DNS rebinding. The validation-only hook does not pin connections.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

from src.logging_config import get_logger

logger = get_logger(__name__)

_ALLOWED_SCHEMES = {"http", "https"}
# IPv6 ranges refused in addition to those covered by is_global.
_REFUSED_IPV6 = tuple(ipaddress.ip_network(net) for net in ("64:ff9b::/96", "fec0::/10", "::/96", "2002::/16"))
_DEFAULT_PORTS = {"http": 80, "https": 443}


class UnsafeOutboundURLError(ValueError):
    """The URL must not be fetched by the server."""


class UnresolvedHostError(UnsafeOutboundURLError):
    """The host did not resolve, so its address could not be checked. A later attempt can succeed."""


def _is_public_ip(raw: str) -> bool:
    ip = ipaddress.ip_address(raw.split("%", 1)[0])  # drop an IPv6 zone id
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if any(ip in network for network in _REFUSED_IPV6):
        return False
    # is_global excludes private, loopback, link-local, shared (100.64/10),
    # reserved and unspecified ranges.
    return ip.is_global and not ip.is_multicast


async def _resolve(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


async def ensure_public_http_url(url: str) -> str:
    """Return a pinning address only if every address of the URL host is public."""
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise UnsafeOutboundURLError("invalid URL") from exc
    scheme = parts.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise UnsafeOutboundURLError("only http and https URLs are allowed")
    host = parts.hostname
    if not host:
        raise UnsafeOutboundURLError("URL has no host")
    if parts.username is not None or parts.password is not None:
        raise UnsafeOutboundURLError("URL must not carry credentials")
    try:
        port = parts.port or _DEFAULT_PORTS[scheme]
    except ValueError as exc:
        raise UnsafeOutboundURLError("invalid port") from exc

    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        try:
            addresses = await _resolve(host, port)
        except OSError as exc:
            raise UnresolvedHostError("host does not resolve") from exc

    if not addresses or not all(_is_public_ip(address) for address in addresses):
        raise UnsafeOutboundURLError("URL targets a non-public address")
    return addresses[0]


async def pin_outbound_request(request: httpx.Request) -> None:
    """Pin one direct request while retaining the original Host header and TLS identity."""
    address = await ensure_public_http_url(str(request.url))
    request.extensions["sni_hostname"] = request.url.raw_host.decode("ascii")
    request.url = request.url.copy_with(host=address)


def public_client(timeout: float) -> httpx.AsyncClient:
    """Return a client for user-supplied URLs.

    Every request is checked and pinned. Connections are not reused, because a
    pinned address can serve several hosts, and redirects are not followed.
    """
    return httpx.AsyncClient(
        timeout=timeout,
        trust_env=False,
        follow_redirects=False,
        limits=httpx.Limits(max_keepalive_connections=0),
        event_hooks={"request": [pin_outbound_request]},
    )


async def guard_outbound_request(request: httpx.Request) -> None:
    """httpx request hook: checks the first request and every redirect hop."""
    try:
        await ensure_public_http_url(str(request.url))
    except UnsafeOutboundURLError as exc:
        logger.warning("Blocked outbound request to %s://%s: %s", request.url.scheme, request.url.host, exc)
        raise
