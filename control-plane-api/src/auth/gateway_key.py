"""Shared X-Gateway-Key check for internal endpoints called by gateways.

Fail-closed: no configured key disables the endpoint (503), and a missing
or unknown key is rejected (401).
"""

import hashlib
import hmac
import logging
import re
from uuid import UUID

from fastapi import Depends, Header, HTTPException

from src.config import settings

logger = logging.getLogger(__name__)


def gateway_key_is_valid(presented_key: str | None, valid_keys: list[str]) -> bool:
    """Return True if presented_key matches one of valid_keys (constant-time per key)."""
    presented = (presented_key or "").encode()
    return bool(presented) and any(hmac.compare_digest(presented, key.encode()) for key in valid_keys)


def require_gateway_key(
    x_gateway_key: str | None = Header(None, alias="X-Gateway-Key"),
) -> None:
    """FastAPI dependency enforcing a valid X-Gateway-Key header."""
    valid_keys = settings.gateway_api_keys_list
    if not valid_keys:
        raise HTTPException(
            status_code=503,
            detail="Internal gateway endpoint disabled (no GATEWAY_API_KEYS configured)",
        )
    if not gateway_key_is_valid(x_gateway_key, valid_keys):
        logger.warning("Rejected internal gateway call with missing or invalid key")
        raise HTTPException(status_code=401, detail="Invalid gateway key")


_SNAPSHOT_SCOPE = re.compile(r"[0-9a-f]{64}:[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def require_snapshot_scope(
    gateway_id: UUID,
    x_gateway_key: str | None = Header(None, alias="X-Gateway-Key"),
    _valid_key: None = Depends(require_gateway_key),
) -> None:
    """Let a valid key read the subscription snapshot of its own gateways only.

    ``GATEWAY_API_KEYS`` is shared by every internal endpoint and does not say which
    gateway holds a key, so the snapshot needs an explicit pair for each gateway.
    """
    pairs = [pair.strip().lower() for pair in settings.GATEWAY_SUBSCRIPTION_SNAPSHOT_SCOPES.split(",") if pair.strip()]
    if not all(_SNAPSHOT_SCOPE.fullmatch(pair) for pair in pairs):
        logger.error("GATEWAY_SUBSCRIPTION_SNAPSHOT_SCOPES has an invalid pair: every snapshot is refused")
        raise HTTPException(status_code=503, detail="Subscription snapshot access is misconfigured")
    wanted = f"{hashlib.sha256((x_gateway_key or '').encode()).hexdigest()}:{gateway_id}"
    if not any(hmac.compare_digest(wanted, pair) for pair in pairs):
        logger.warning("Refused the subscription snapshot of gateway %s to a key without that scope", gateway_id)
        raise HTTPException(status_code=403, detail="This key may not read this gateway's subscriptions")
