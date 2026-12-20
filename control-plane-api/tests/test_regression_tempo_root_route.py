# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import pytest

from src.services.tempo_service import _map_spans


@pytest.mark.parametrize(
    ("attributes", "expected_path"),
    [
        ({"http.route": "/v1/orders"}, "/v1/orders"),
        (
            {"http.target": "/orders/42", "http.url": "https://example.org/orders/42", "http.route": "/orders"},
            "/orders/42",
        ),
        ({"http.url": "https://example.org/orders/42", "http.route": "/orders"}, "https://example.org/orders/42"),
        ({}, "http.request"),
    ],
)
def test_regression_tempo_root_route(attributes: dict[str, str], expected_path: str) -> None:
    span = {
        "name": "http.request",
        "attributes": [{"key": key, "value": {"stringValue": value}} for key, value in attributes.items()],
    }

    _, root = _map_spans({"batches": [{"scopeSpans": [{"spans": [span]}]}]})

    assert root["path"] == expected_path
