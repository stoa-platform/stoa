# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for Kong rate-limit intervals (CAB-2956)."""

import pytest

from src.adapters.kong.mappers import map_policy_to_kong_plugin


@pytest.mark.parametrize(
    ("interval", "max_requests", "expected_config"),
    [
        (1, 1000, {"second": 1000}),
        (60, 1000, {"minute": 1000}),
        (3600, 1000, {"hour": 1000}),
        (86400, 1000, {"day": 1000}),
        (30, 100, {"minute": 200}),
        (120, 101, {"minute": 50}),
        (120, 1, {"minute": 1}),
        (7200, 241, {"minute": 2}),
    ],
    ids=["second", "minute", "hour", "day", "sub-minute-window", "round-down", "minimum-one", "two-hour-window"],
)
def test_regression_cab_2956_kong_rate_limit_interval(
    interval: int, max_requests: int, expected_config: dict[str, int]
) -> None:
    plugin = map_policy_to_kong_plugin(
        {"type": "rate_limit", "config": {"maxRequests": max_requests, "intervalSeconds": interval}},
        "test-service",
    )

    assert plugin["config"] == expected_config


def test_regression_cab_2956_kong_rate_limit_defaults_to_minute() -> None:
    plugin = map_policy_to_kong_plugin({"type": "rate_limit", "config": {"maxRequests": 25}}, "test-service")

    assert plugin["config"] == {"minute": 25}


@pytest.mark.parametrize("interval", [0, -60, 1.5, 60.0, "60", True, None, []])
def test_regression_cab_2956_kong_rejects_invalid_rate_limit_interval(interval: object) -> None:
    with pytest.raises(ValueError, match="intervalSeconds must be a positive integer"):
        map_policy_to_kong_plugin(
            {"type": "rate_limit", "config": {"maxRequests": 100, "intervalSeconds": interval}},
            "test-service",
        )
