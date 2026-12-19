# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import pytest

from tests.test_monitoring_service import parse_server_timing


@pytest.mark.parametrize("duration", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_regression_server_timing_ignores_non_finite_durations(duration: str) -> None:
    assert parse_server_timing(f"backend;dur={duration}") == {}


def test_regression_server_timing_preserves_finite_stages() -> None:
    header = "cache;dur=0, backend;dur=NaN, total;dur=12.34"
    assert parse_server_timing(header) == {"cache": 0.0, "total": 12.34}
