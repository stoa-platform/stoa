# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.opensearch.audit_middleware import parse_server_timing


def test_regression_server_timing_empty_stage() -> None:
    assert parse_server_timing(" ;dur=3, cache;dur=0") == {"cache": 0.0}
