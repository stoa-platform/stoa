# regression for CAB-3272

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import export_decisions_archive as archive  # noqa: E402
from test_export_decisions import legacy_health_bytes  # noqa: E402


def test_regression_cab_3272_accepts_offset_with_59_minutes() -> None:
    updated_at = "2026-11-20T10:00:00+01:59"
    health = archive.parse_and_validate_health(legacy_health_bytes(updated_at=updated_at))
    assert health["updated_at"] == updated_at


@pytest.mark.parametrize("offset", ["+01:60", "-01:60", "+24:00"])
def test_regression_cab_3272_rejects_invalid_offset(offset: str) -> None:
    raw = legacy_health_bytes(updated_at=f"2026-11-20T10:00:00{offset}")
    with pytest.raises(archive.ExportValidationError, match="invalid updated_at"):
        archive.parse_and_validate_health(raw)
