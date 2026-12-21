"""Welcome endpoint for invite token validation."""

import re
from urllib.parse import quote, urlparse

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.config import settings
from control_plane.database import get_db
from control_plane.models.prospect_event import EventType
from control_plane.services import event_service, invite_service

router = APIRouter(tags=["welcome"])


@router.get(
    "/welcome/{token}",
    response_class=RedirectResponse,
    status_code=status.HTTP_302_FOUND,
    summary="Validate invite and redirect to portal",
    description="Validates the invite token and redirects to the onboarding portal.",
    responses={
        302: {"description": "Redirect to portal onboarding page"},
        404: {"description": "Token not found"},
        410: {"description": "Token has expired"},
    },
)
async def welcome(
    token: str,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Validate invite token and redirect to portal.

    Flow:
    1. Look up invite by token
    2. Check if token exists and hasn't expired
    3. Mark invite as opened (if first time)
    4. Record invite_opened event
    5. 302 redirect to portal with token

    Args:
        token: Invite token from URL
        db: Database session

    Returns:
        A 302 redirect to the portal or a 410 JSON response for an expired link.

    Raises:
        HTTPException: 404 if the token is missing, 400 for an invalid token or redirect.
    """
    # Look up invite
    invite = await invite_service.get_invite_by_token(db, token)

    if not invite:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "invite_not_found", "message": "Invalid invite token"},
        )

    if invite.is_expired:
        await invite_service.mark_invite_expired(db, invite)
        # Return normally so get_db commits the status change.
        return JSONResponse(
            status_code=status.HTTP_410_GONE,
            content={
                "detail": {"code": "invite_expired", "message": "This invite link has expired"}
            },
        )

    # Mark as opened (idempotent - only updates if still pending)
    await invite_service.mark_invite_opened(db, invite)

    # Record invite_opened event. Do not store the token.
    await event_service.record_event_simple(
        db,
        invite_id=invite.id,
        event_type=EventType.INVITE_OPENED,
        metadata={"source": "welcome"},
    )

    # Validate token format (alphanumeric + hyphens only, prevent injection)
    if not re.match(r"^[a-zA-Z0-9\-_]+$", token):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_token_format", "message": "Invalid token format"},
        )

    # Build redirect URL — fixed path with URL-encoded token as query param
    allowed_host = urlparse(settings.portal_url).netloc
    redirect_url = f"{settings.portal_url}/onboarding?token={quote(token, safe='')}"

    # Validate redirect stays within our domain (prevents open redirect)
    parsed = urlparse(redirect_url)
    if parsed.netloc != allowed_host:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_redirect", "message": "Invalid redirect target"},
        )

    # Create redirect response with custom header
    response = RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)
    response.headers["X-Invite-Id"] = str(invite.id)

    return response
