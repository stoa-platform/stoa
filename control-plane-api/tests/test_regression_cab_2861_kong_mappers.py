# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for Kong rate-limit configuration keys."""

import pytest

from src.adapters.kong.mappers import map_policy_to_kong_plugin


@pytest.mark.parametrize(
    ("window_seconds", "expected_config"),
    [(60, {"minute": 300}), (1, {"second": 300})],
)
def test_regression_cab_2861_kong_accepts_legacy_rate_limit_keys(
    window_seconds: int, expected_config: dict[str, int]
) -> None:
    plugin = map_policy_to_kong_plugin(
        {"type": "rate_limit", "config": {"max_requests": 300, "window_seconds": window_seconds}},
        "test-service",
    )

    assert plugin["config"] == expected_config


@pytest.mark.parametrize(
    "legacy_config",
    [pytest.param({}, id="canonical-only"), pytest.param({"max_requests": 300, "window_seconds": 1}, id="conflict")],
)
def test_regression_cab_2861_kong_prefers_canonical_rate_limit_keys(legacy_config: dict[str, int]) -> None:
    config = {**legacy_config, "maxRequests": 120, "intervalSeconds": 60}
    plugin = map_policy_to_kong_plugin({"type": "rate_limit", "config": config}, "test-service")

    assert plugin["config"] == {"minute": 120}
