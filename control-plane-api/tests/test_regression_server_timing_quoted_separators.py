# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from tests.test_monitoring_service import parse_server_timing


def test_regression_server_timing_quoted_separators() -> None:
    header = 'db;desc="read, primary";dur=12, cache;desc="hit;dur=99;warm", app;dur=0'
    assert parse_server_timing(header) == {"db": 12.0, "app": 0.0}

    escaped = r'db;desc="read \"a, b;dur=99;\"";dur=3, app;dur=1'
    assert parse_server_timing(escaped) == {"db": 3.0, "app": 1.0}
