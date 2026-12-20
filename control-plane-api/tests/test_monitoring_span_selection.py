# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Tests for transaction span selection from collapsed OpenSearch hits."""

from src.services.monitoring_service import _select_transaction_span_hit


def _span_hit(name: str) -> dict:
    return {
        "_source": {
            "name": name,
            "span.attributes.http@method": "GET",
            "span.attributes.http@route": "/v1/apis",
            "span.attributes.http@status_code": 200,
        },
    }


def _collapsed_hit(*spans: dict) -> dict:
    return {
        **spans[0],
        "inner_hits": {"transaction_spans": {"hits": {"hits": list(spans)}}},
    }


def test_complete_http_request_beats_complete_proxy_dynamic() -> None:
    proxy = _span_hit("proxy.dynamic")
    request = _span_hit("http.request")

    assert _select_transaction_span_hit(_collapsed_hit(proxy, request)) is request


def test_complete_proxy_dynamic_beats_http_request_without_route() -> None:
    request = _span_hit("http.request")
    del request["_source"]["span.attributes.http@route"]
    proxy = _span_hit("proxy.dynamic")

    assert _select_transaction_span_hit(_collapsed_hit(request, proxy)) is proxy


def test_returns_original_hit_without_inner_hits() -> None:
    hit = _span_hit("http.request")

    assert _select_transaction_span_hit(hit) is hit


def test_unknown_span_name_ranks_after_lowest_priority_known_name() -> None:
    unknown = _span_hit("custom.operation")
    register = _span_hit("stoa-connect.register")

    assert _select_transaction_span_hit(_collapsed_hit(unknown, register)) is register
