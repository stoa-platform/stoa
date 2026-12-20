# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for AWS usage plan rounding and mapper defaults."""

from src.adapters.aws.mappers import (
    map_api_spec_to_aws,
    map_aws_api_key_to_cp,
    map_aws_usage_plan_to_policy,
    map_policy_to_aws_usage_plan,
)


def test_regression_cab3121_usage_plan_rate_round_trip() -> None:
    for max_requests in range(1, 2001):
        policy = {"id": "p", "config": {"max_requests": max_requests, "window_seconds": 60}}
        plan = map_policy_to_aws_usage_plan(policy, "t1")

        assert map_aws_usage_plan_to_policy(plan)["config"]["max_requests"] == max_requests


def test_regression_cab3121_usage_plan_defaults_to_daily_quota() -> None:
    plan = {"throttle": {"rateLimit": 2, "burstLimit": 4}, "quota": {"limit": 10}}

    assert map_aws_usage_plan_to_policy(plan)["config"] == {
        "max_requests": 120,
        "window_seconds": 60,
        "burst_limit": 4,
        "quota_limit": 10,
        "quota_period": "DAY",
    }


def test_regression_cab3121_api_spec_mapping() -> None:
    api = map_api_spec_to_aws({"name": "My API", "id": "a1"}, "T1")

    assert api["name"] == "stoa-t1-my-api"
    assert api["endpointConfiguration"]["types"] == ["REGIONAL"]
    assert api["tags"]["stoa-api-id"] == "a1"


def test_regression_cab3121_api_key_defaults_to_disabled() -> None:
    assert map_aws_api_key_to_cp({"id": "k"})["enabled"] is False
