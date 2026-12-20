from datetime import UTC, datetime, timedelta

from src.services.trial_service import check_trial_expiry, get_trial_status


def test_regression_trial_grace_day_31_remains_active() -> None:
    started = datetime.now(UTC) - timedelta(days=31)
    settings = {"is_trial": True, "trial_started_at": started.isoformat()}

    check_trial_expiry(settings)
    status = get_trial_status(settings)

    assert status is not None
    assert "expired" not in status
