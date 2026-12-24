import hashlib
import hmac
import logging
import time

from fastapi import Header, HTTPException, Request, status

from src.config import INTERNAL_AUDIT_HMAC_SECRET_PLACEHOLDER, settings

logger = logging.getLogger(__name__)

_AUTH_SCHEME = "HMAC-SHA256 "
_REPLAY_WINDOW_SECONDS = 300


class InternalHmacSecretMissingError(RuntimeError):
    """Production runs without a private INTERNAL_AUDIT_HMAC_SECRET."""

    def __init__(self) -> None:
        super().__init__("INTERNAL_AUDIT_HMAC_SECRET must be set to a private value in production; refusing to start")


def _shared_secret() -> str:
    secret = settings.INTERNAL_AUDIT_HMAC_SECRET
    if hasattr(secret, "get_secret_value"):
        return str(secret.get_secret_value())
    return str(secret)


def _secret_is_missing() -> bool:
    """True when the secret is blank or still the public default."""
    return _shared_secret().strip() in ("", INTERNAL_AUDIT_HMAC_SECRET_PLACEHOLDER)


def ensure_internal_audit_hmac_secret() -> None:
    """Startup check: refuse production without a private secret, warn elsewhere."""
    if not _secret_is_missing():
        return
    if settings.ENVIRONMENT == "production":
        raise InternalHmacSecretMissingError()
    logger.warning("INTERNAL_AUDIT_HMAC_SECRET is not set: routes that verify an internal signature answer 503")


async def verify_internal_hmac(
    request: Request,
    authorization: str | None = Header(None, alias="Authorization"),
    x_timestamp: str | None = Header(None, alias="X-Timestamp"),
) -> None:
    if _secret_is_missing():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Internal signature verification is not configured"
        )

    if not authorization or not authorization.startswith(_AUTH_SCHEME) or not x_timestamp:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal signature")

    try:
        timestamp = int(x_timestamp)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal signature") from exc

    if abs(int(time.time()) - timestamp) > _REPLAY_WINDOW_SECONDS:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal signature")

    body = await request.body()
    body_hash = hashlib.sha256(body).hexdigest()
    signing_string = f"{timestamp}\n{request.method.upper()}\n{request.url.path}\n{body_hash}"
    expected = hmac.new(_shared_secret().encode("utf-8"), signing_string.encode("utf-8"), hashlib.sha256).hexdigest()
    supplied = authorization.removeprefix(_AUTH_SCHEME).strip()

    if not hmac.compare_digest(expected, supplied):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal signature")
