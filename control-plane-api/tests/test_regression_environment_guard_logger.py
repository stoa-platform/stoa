"""Regression test for CAB-3249: environment_guard must use structlog logger."""

import pytest
from fastapi import HTTPException

from src.auth.dependencies import User
from src.auth.environment_guard import require_writable_environment


def test_regression_cab_3249_viewer_write_in_prod_returns_403() -> None:
    """Writing in read-only prod as viewer raises 403 without TypeError on logger.warning."""
    user = User(
        id="user-1",
        email="alice@example.com",
        username="alice",
        roles=["viewer"],
    )

    with pytest.raises(HTTPException) as exc_info:
        require_writable_environment(environment="prod", user=user)

    assert exc_info.value.status_code == 403
