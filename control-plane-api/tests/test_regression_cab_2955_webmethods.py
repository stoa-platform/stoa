"""CAB-2955: rate limits survive a partially migrated configuration."""

from src.adapters.webmethods.mappers import map_policy_to_webmethods


def test_regression_cab_2955_mixed_rate_limit_keys() -> None:
    policy = {
        "name": "mixed-rate-limit",
        "type": "rate_limit",
        "config": {"maxRequests": 250, "max_requests": 500, "window_seconds": 30},
    }

    action = map_policy_to_webmethods(policy)["policyAction"]

    assert action["type"] == "throttlingPolicy"
    assert action["parameters"] == {"maxRequestCount": 250, "intervalInSeconds": 30}
