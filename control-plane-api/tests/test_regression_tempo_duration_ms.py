# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import pytest

from src.services.tempo_service import _map_trace_to_summary


@pytest.mark.parametrize(
    ("trace", "expected_ms"),
    [
        ({"durationMs": "150"}, 150),
        ({"durationMs": 150}, 150),
        ({}, 0),
        ({"durationMs": None}, 0),
        ({"durationMs": 0}, 0),
        ({"durationMs": -1}, 0),
    ],
)
def test_regression_tempo_duration_ms(trace: dict[str, int | str | None], expected_ms: int) -> None:
    assert _map_trace_to_summary(trace).total_duration_ms == expected_ms
