# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Every selector of a tenant user's PromQL query is limited to their tenant."""

import contextlib
import time
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.promql_scope import scope_to_tenant

T = 'tenant_id="acme"'


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("a + b", f"a{{{T}}} + b{{{T}}}"),
        ('a{x="1"} or b', f'a{{x="1", {T}}} or b{{{T}}}'),
        ('{__name__=~".+"}', f'{{__name__=~".+", {T}}}'),
        ('a{x="}"} / b{}', f'a{{x="}}", {T}}} / b{{{T}}}'),
        ("a{x='1',}", f"a{{x='1', {T}}}"),
        ("a offset 5m", f"a{{{T}}} offset 5m"),
        ("a[5m:1m] @ 100", f"a{{{T}}}[5m:1m] @ 100"),
        ("sum by (tool) (rate(a[5m]))", f"sum by (tool) (rate(a{{{T}}}[5m]))"),
        ("SUM BY (x) (a)", f"SUM BY (x) (a{{{T}}})"),
        ("sum(a) by (le) * 1000 or vector(0)", f"sum(a{{{T}}}) by (le) * 1000 or vector(0)"),
        ("a * on (x) group_left (y) b", f"a{{{T}}} * on (x) group_left (y) b{{{T}}}"),
        ("sum + 1.5e3", f"sum{{{T}}} + 1.5e3"),
        ('label_replace(a, "x", "$1", "y", "(.*)")', f'label_replace(a{{{T}}}, "x", "$1", "y", "(.*)")'),
        ('count(count by (c) (a{c!="u"})) > bool 0', f'count(count by (c) (a{{c!="u", {T}}})) > bool 0'),
    ],
)
def test_regression_every_selector_is_scoped(query: str, expected: str) -> None:
    assert scope_to_tenant(query, "acme") == expected


@pytest.mark.parametrize(
    "query", ['a{x="1" or y="2"}', "a # b", 'a{x="1"', "a{", '{"a"}', "WITH (x = a) x", "a; b", '"a']
)
def test_regression_unknown_syntax_is_refused(query: str) -> None:
    with pytest.raises(ValueError, match="Unsupported PromQL"):
        scope_to_tenant(query, "acme")


def test_regression_tenant_value_is_escaped() -> None:
    assert scope_to_tenant("a", 'x"} or b{y="') == 'a{tenant_id="x\\"} or b{y=\\""}'


def test_regression_proxy_scopes_or_refuses(app_with_tenant_admin: FastAPI) -> None:
    with patch("src.routers.metrics_proxy._prometheus") as prometheus:
        prometheus.query = AsyncMock(return_value={"resultType": "vector", "result": []})
        client = TestClient(app_with_tenant_admin)
        assert client.get("/v1/metrics/query", params={"query": 'a{x="1"} or b'}).status_code == 200
        prometheus.query.assert_awaited_once_with(f'a{{x="1", {T}}} or b{{{T}}}')
        assert client.get("/v1/metrics/query", params={"query": "a # b"}).status_code == 400
        assert prometheus.query.await_count == 1


@pytest.mark.parametrize("path", ["query?query=up", "query_range?query=up&start=1&end=2"])
def test_regression_user_without_tenant_is_refused(app_with_no_tenant_user: FastAPI, path: str) -> None:
    with patch("src.routers.metrics_proxy._prometheus") as prometheus:
        assert TestClient(app_with_no_tenant_user).get(f"/v1/metrics/{path}").status_code == 403
        prometheus.assert_not_called()


@pytest.mark.parametrize(
    ("head", "unit"),
    [("a{", " "), ('a{b="c"', " "), ('a{b="c",', " "), ("a", " "), ("by (", "a "), ("", '{a="b" , '), ('"', "\\")],
)
def test_regression_long_query_takes_linear_time(head: str, unit: str) -> None:
    query = (head + unit * 100_000)[:100_000]
    start = time.process_time()
    with contextlib.suppress(ValueError):
        scope_to_tenant(query, "acme")
    assert time.process_time() - start < 5  # About 0.2 s; quadratic matching takes about 30 s.
