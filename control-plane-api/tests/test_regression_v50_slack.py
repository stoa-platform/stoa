# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.notifications import templates


def test_regression_slack_deploy_failed_escapes_mrkdwn_once() -> None:
    message = templates.format_message(
        "deployment.failed",
        {
            "api_name": "orders<&>",
            "version": "2<rc&1>",
            "error_message": """Expected "ready" & got '<pending>'""",
        },
    )

    assert message == (
        """:x: *orders&lt;&amp;&gt;* v2&lt;rc&amp;1&gt; FAILED — Expected "ready" &amp; got '&lt;pending&gt;'\n"""
        "  Tenant: unknown | Env: UNKNOWN\n"
        "  → Run: `stoa logs orders&lt;&amp;&gt;`"
    )


def test_regression_slack_deploy_failed_escapes_fallback_label() -> None:
    message = templates.format_message("deployment.failed", {"api_name": None, "api_id": "id<&>", "version": 2})

    assert message is not None
    assert "*id&lt;&amp;&gt;* v2 FAILED — unknown error" in message
    assert message.endswith("Run: `stoa deploy list`")
