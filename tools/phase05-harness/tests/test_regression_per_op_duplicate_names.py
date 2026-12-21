# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for colliding sanitized op_ids in build_per_op (CAB-3228)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from build_enriched import build_enriched, build_per_op  # noqa: E402


def test_regression_cab_3228_colliding_paths_yield_distinct_names() -> None:
    spec = {
        "openapi": "3.0.3",
        "info": {"title": "Banking"},
        "paths": {
            "/accounts/{id}": {
                "get": {"summary": "Get account by template id"},
            },
            "/accounts/id": {
                "get": {"summary": "Get static id account"},
            },
        },
    }

    tools = build_per_op(spec, tenant="demo", api_id="banking")
    names = [t["name"] for t in tools]

    assert len(names) == 2
    assert len(set(names)) == 2
    assert names == [
        "demo-banking-get_accounts_id",
        "demo-banking-get_accounts_id_2",
    ]

    enriched = build_enriched(spec, tenant="demo", api_id="banking")
    expected_from_enriched = sorted(
        f"demo-banking-{op_id}"
        for op_id in enriched["inputSchema"]["properties"]["action"]["enum"]
    )
    assert names == expected_from_enriched


def test_regression_cab_3228_colliding_sanitized_operation_ids_deduped() -> None:
    spec = {
        "openapi": "3.0.3",
        "info": {"title": "Items"},
        "paths": {
            "/a": {"get": {"operationId": "get-item"}},
            "/b": {"get": {"operationId": "get.item"}},
            "/c": {"get": {"operationId": "get_item"}},
        },
    }

    tools = build_per_op(spec, tenant="demo", api_id="items")
    names = [t["name"] for t in tools]

    assert names == [
        "demo-items-get_item",
        "demo-items-get_item_2",
        "demo-items-get_item_3",
    ]


def test_regression_cab_3228_non_colliding_names_unchanged() -> None:
    spec = {
        "openapi": "3.0.3",
        "info": {"title": "Banking"},
        "paths": {
            "/accounts": {
                "get": {"summary": "List accounts"},
                "post": {"summary": "Create account"},
            },
            "/users/{userId}": {
                "get": {"operationId": "getUser", "summary": "Get user"},
            },
        },
    }

    tools = build_per_op(spec, tenant="demo", api_id="banking")
    names = [t["name"] for t in tools]

    assert names == [
        "demo-banking-getUser",
        "demo-banking-get_accounts",
        "demo-banking-post_accounts",
    ]
