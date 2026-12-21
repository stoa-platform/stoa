# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import re
from pathlib import Path

LOGIN_TEMPLATE = Path(__file__).parents[1] / "themes/stoa/login/login.ftl"


def username_placeholder(*, login_with_email_allowed: bool) -> str:
    template = LOGIN_TEMPLATE.read_text(encoding="utf-8")
    # FreeMarker directives inside attributes have their own closing ">".
    inputs = re.findall(r"<input\b(?:[^<>]|</?#[^>]*>)*>", template)
    username = [tag for tag in inputs if re.search(r'\sid="username"', tag)]
    assert len(username) == 1, "Expected exactly one username input"

    condition = re.search(
        r'\splaceholder="<#if\s+realm\.loginWithEmailAllowed>'
        r'(?P<enabled>[^<]*)<#else>(?P<disabled>[^<]*)</#if>"',
        username[0],
    )
    assert condition, "Username placeholder must check realm.loginWithEmailAllowed"
    return condition.group("enabled" if login_with_email_allowed else "disabled")


def test_regression_cab_3276_username_only():
    assert username_placeholder(login_with_email_allowed=False) == '${msg("username")}'


def test_regression_cab_3276_email_allowed():
    assert username_placeholder(login_with_email_allowed=True) == '${msg("enterEmail")}'
