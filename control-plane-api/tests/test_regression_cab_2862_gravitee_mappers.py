"""Regression tests for Gravitee rate-limit policy keys (CAB-2862)."""

from src.adapters.gravitee.mappers import map_policy_to_gravitee_plan


def test_regression_cab_2862_accepts_legacy_rate_limit_keys() -> None:
    for window_seconds, expected_minutes in ((60, 1), (120, 2)):
        plan = map_policy_to_gravitee_plan(
            {"type": "rate_limit", "config": {"max_requests": 300, "window_seconds": window_seconds}},
            api_name="example-api",
        )

        rate = plan["flows"][0]["request"][0]["configuration"]["rate"]
        assert rate["limit"] == 300
        assert rate["periodTime"] == expected_minutes
        assert rate["periodTimeUnit"] == "MINUTES"


def test_regression_cab_2862_prefers_camel_case_rate_limit_keys() -> None:
    config = {"maxRequests": 250, "intervalSeconds": 1}
    plan = map_policy_to_gravitee_plan({"type": "rate_limit", "config": config}, api_name="example-api")
    mixed_plan = map_policy_to_gravitee_plan(
        {"type": "rate_limit", "config": {**config, "max_requests": 300, "window_seconds": 60}},
        api_name="example-api",
    )

    rate = plan["flows"][0]["request"][0]["configuration"]["rate"]
    assert rate == {"limit": 250, "periodTime": 1, "periodTimeUnit": "SECONDS"}
    assert mixed_plan == plan
