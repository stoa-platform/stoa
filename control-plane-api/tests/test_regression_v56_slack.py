# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import pytest

from src.notifications.templates import format_message


@pytest.mark.parametrize(
    ("event", "extra", "expected"),
    [
        ("deployment.started", {}, "v1&amp;2 → *dev&lt;a&gt;*"),
        ("deployment.started", {"rollback_of": "a`<&>123456"}, "Reverting: `a'&lt;&amp;&gt;123`"),
        ("deployment.completed", {}, "v1&amp;2 deployed successfully"),
        ("deployment.rolledback", {"rollback_version": "0<rc>"}, "rolled back to v0&lt;rc&gt;"),
    ],
)
def test_regression_slack_deployment_fields(event: str, extra: dict[str, str], expected: str) -> None:
    message = format_message(
        event,
        {
            "api_id": "orders<&>",
            "version": "1&2",
            "tenant_id": "a&b",
            "environment": "dev<a>",
            "deployed_by": "team<ops>",
            **extra,
        },
    )

    assert message is not None
    assert "*orders&lt;&amp;&gt;*" in message
    assert "Tenant: a&amp;b | Env: DEV&lt;A&gt;" in message
    assert expected in message
    if event == "deployment.started":
        assert "*dev&lt;a&gt;*" in message
        assert "team&lt;ops&gt;" in message


def test_regression_slack_failure_label_and_deployment_id() -> None:
    message = format_message(
        "deployment.failed",
        {"api_name": "ord`ers<&>", "deployment_id": "12`&<ab>tail", "tenant_id": "a&b", "environment": "dev<a>"},
    )

    assert message == (
        ":x: *ord'ers&lt;&amp;&gt;* v? FAILED — unknown error\n"
        "  Tenant: a&amp;b | Env: DEV&lt;A&gt;\n"
        "  Deployment: `12'&amp;&lt;ab&gt;`\n"
        "  → Run: `stoa logs ord'ers&lt;&amp;&gt;`"
    )


@pytest.mark.parametrize("event", ["promotion.pending_approval", "promotion.approved", "promotion.rolled_back"])
def test_regression_slack_promotion_fields(event: str) -> None:
    message = format_message(
        event,
        {
            "api_name": "orders<&>",
            "source_environment": "dev<a>",
            "target_environment": "qa&test",
            "requested_by": "team<ops>",
            "approved_by": "lead&team",
            "tenant_id": "a&b",
            "message": 'Check "a" & <b>',
            "console_url": "https://example.org/a&b",
        },
    )

    assert message is not None
    assert "*orders&lt;&amp;&gt;* DEV&lt;A&gt; → QA&amp;TEST" in message
    assert ("lead&amp;team" if event == "promotion.approved" else "team&lt;ops&gt;") in message
    if event == "promotion.pending_approval":
        assert "Tenant: a&amp;b" in message
        assert 'Message: _Check "a" &amp; &lt;b&gt;_' in message
        assert "<https://example.org/a&amp;b/promotions|Review in Console>" in message


@pytest.mark.parametrize(
    "base",
    ["http://host", "https://", "https://host|other", "https://[", "https://host:bad", "https://host\n"],
)
def test_regression_invalid_console_base(base: str) -> None:
    event = "promotion.pending_approval"
    assert format_message(event, {"console_url": base}) == format_message(event, {})


def test_regression_slack_text_and_link() -> None:
    message = format_message(
        "promotion.pending_approval",
        {"message": "*check_qa~", "console_url": "https://example.org/team_a/~ops/"},
    )

    assert message is not None
    assert "Message: _\uff0acheck\uff3fqa\uff5e_" in message
    assert message.endswith("\n  → <https://example.org/team_a/~ops/promotions|Review in Console>")


def test_regression_slack_cli_name() -> None:
    message = format_message("deployment.failed", {"api_name": "orders_api*~"})

    assert message is not None
    assert "*orders\uff3fapi\uff0a\uff5e*" in message
    assert message.endswith("Run: `stoa logs orders_api*~`")
