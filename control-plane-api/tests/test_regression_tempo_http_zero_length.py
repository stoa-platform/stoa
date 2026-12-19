# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.tempo_service import _map_spans


def test_regression_tempo_http_zero_length_and_empty_user_agent() -> None:
    span = {
        "attributes": [
            {"key": "http.request_content_length", "value": {"intValue": 0}},
            {"key": "http.user_agent", "value": {"stringValue": ""}},
        ],
    }

    spans, _ = _map_spans({"batches": [{"scopeSpans": [{"spans": [span]}]}]})

    assert spans[0].metadata == {"request_content_length": 0, "user_agent": ""}
