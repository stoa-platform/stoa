# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for Kong rate-limit intervals."""

import pytest

from src.adapters.kong.mappers import map_kong_plugin_to_policy, map_policy_to_kong_plugin


@pytest.mark.parametrize(
    ("interval", "max_requests", "expected_config"),
    [
        (1, 1000, {"second": 1000}),
        (60, 1000, {"minute": 1000}),
        (3600, 1000, {"hour": 1000}),
        (86400, 1000, {"day": 1000}),
        (30, 100, {"second": 3}),
        (120, 101, {"minute": 50}),
        (7200, 241, {"hour": 120}),
        (172800, 5, {"day": 2}),
        (172800, 1000, {"day": 500}),
    ],
    ids=[
        "second",
        "minute",
        "hour",
        "day",
        "sub-minute-window",
        "round-down",
        "two-hour-window",
        "two-day-window-round-down",
        "two-day-window",
    ],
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


@pytest.mark.parametrize("max_requests", [0, -1, 1.5, 1.0, "1", True, False, None, []])
def test_regression_cab_2956_kong_rejects_invalid_rate_limit_count(max_requests: object) -> None:
    with pytest.raises(ValueError, match="maxRequests must be a positive integer"):
        map_policy_to_kong_plugin(
            {"type": "rate_limit", "config": {"maxRequests": max_requests, "intervalSeconds": 60}},
            "test-service",
        )


@pytest.mark.parametrize(("interval", "max_requests"), [(120, 1), (30, 10), (172800, 1)])
def test_regression_cab_2956_kong_rejects_unrepresentable_rate_limit(interval: int, max_requests: int) -> None:
    with pytest.raises(ValueError, match="Kong cannot express this rate limit without increasing the allowed rate"):
        map_policy_to_kong_plugin(
            {"type": "rate_limit", "config": {"maxRequests": max_requests, "intervalSeconds": interval}},
            "test-service",
        )


@pytest.mark.parametrize("interval", [1, 60, 3600, 86400])
def test_regression_cab_2956_kong_round_trips_standard_intervals(interval: int) -> None:
    config = {"maxRequests": 123, "intervalSeconds": interval}
    plugin = map_policy_to_kong_plugin({"type": "rate_limit", "config": config}, "test-service")

    assert map_kong_plugin_to_policy(plugin)["config"] == config


@pytest.mark.parametrize("interval", [7, 30, 45, 90, 120, 7200, 172800])
@pytest.mark.parametrize("max_requests", [1, 5, 10, 30, 100, 101, 241, 1000])
def test_regression_cab_2956_kong_nonstandard_interval_never_increases_rate(interval: int, max_requests: int) -> None:
    policy = {"type": "rate_limit", "config": {"maxRequests": max_requests, "intervalSeconds": interval}}
    try:
        plugin = map_policy_to_kong_plugin(policy, "test-service")
    except ValueError as error:
        assert "without increasing the allowed rate" in str(error)
        return

    config = map_kong_plugin_to_policy(plugin)["config"]
    assert config["intervalSeconds"] <= interval
    assert 0 < config["maxRequests"] * interval <= max_requests * config["intervalSeconds"]


@pytest.mark.parametrize(
    ("config", "max_requests", "interval"),
    [
        pytest.param({"second": 5}, 5, 1, id="second"),
        pytest.param({"hour": 1000}, 1000, 3600, id="hour"),
        pytest.param({"day": 10}, 10, 86400, id="day"),
        pytest.param({"second": 1, "minute": 30, "hour": 1200, "day": 40000}, 1200, 3600, id="strictest-rate"),
        pytest.param({"hour": 3600, "minute": 60, "second": 1}, 1, 1, id="equal-rates-prefer-shortest-window"),
        pytest.param({"second": 10**18, "minute": 60 * 10**18 - 1}, 60 * 10**18 - 1, 60, id="exact-rate-comparison"),
        pytest.param({"second": None, "minute": True, "hour": "1000", "day": 10}, 10, 86400, id="ignore-invalid-units"),
        pytest.param({"second": False, "minute": 0, "hour": -5, "day": 1.0}, 100, 1, id="all-units-invalid"),
        pytest.param({}, 100, 1, id="empty-config"),
    ],
)
def test_regression_cab_2956_kong_reads_rate_limit(config: dict[str, object], max_requests: int, interval: int) -> None:
    policy = map_kong_plugin_to_policy({"name": "rate-limiting", "config": config})

    assert policy["type"] == "rate_limit"
    assert policy["config"] == {"maxRequests": max_requests, "intervalSeconds": interval}
