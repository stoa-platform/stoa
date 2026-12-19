# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import pytest

from src.notifications import templates


@pytest.mark.parametrize(
    ("api_name", "expected_label", "expected_hint"),
    [
        (None, "api-123", "stoa deploy list"),
        ("", "api-123", "stoa deploy list"),
        ("customer-api", "customer-api", "stoa logs customer-api"),
    ],
)
def test_regression_deployment_notification_label_fallback(
    api_name: str | None, expected_label: str, expected_hint: str
) -> None:
    message = templates.format_message("deployment.failed", {"api_name": api_name, "api_id": "api-123"})

    assert message is not None
    assert f"*{expected_label}*" in message
    assert f"Run: `{expected_hint}`" in message
