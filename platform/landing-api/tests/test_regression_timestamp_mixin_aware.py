"""Regression tests for timezone-aware TimestampMixin defaults (CAB-3234)."""

from control_plane.models.api_key import ApiKey
from control_plane.models.invite import Invite


def test_regression_cab_3234_invite_created_at_default_is_aware() -> None:
    value = Invite.__table__.c.created_at.default.arg(None)

    assert value.tzinfo is not None
    assert value.utcoffset().total_seconds() == 0


def test_regression_cab_3234_api_key_created_at_default_is_aware() -> None:
    value = ApiKey.__table__.c.created_at.default.arg(None)

    assert value.tzinfo is not None
    assert value.utcoffset().total_seconds() == 0
