# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.gateway_overview_service import _safe_url


def test_regression_gateway_overview_ipv6() -> None:
    for url in (
        "https://[2001:db8::1]:8443/api",
        "https://[2001:db8::1]/api",
        "https://192.0.2.1:8443/api",
        "https://backend.example.com/api",
    ):
        assert _safe_url(url) == url
