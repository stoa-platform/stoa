# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.tempo_service import _map_trace_to_summary


def test_regression_tempo_root_name() -> None:
    for name in (None, 42):
        summary = _map_trace_to_summary({"rootTraceName": name})
        assert (summary.method, summary.path) == ("GET", "")

    summary = _map_trace_to_summary({"rootTraceName": "POST /orders"})
    assert (summary.method, summary.path) == ("POST", "/orders")
