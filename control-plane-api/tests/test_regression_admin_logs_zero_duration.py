# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from unittest.mock import Mock

from src.core.pii import PIIMasker
from src.services.admin_logs_service import AdminLogsService
from src.services.loki_client import LokiClient


def test_regression_admin_logs_preserves_zero_duration() -> None:
    service = AdminLogsService(Mock(spec=LokiClient), PIIMasker())

    assert service._to_entry({"raw": '{"duration_ms": 0}'}).duration_ms == 0.0
    assert service._to_entry({"raw": '{"fields": {"duration_ms": 0}, "duration_ms": 5}'}).duration_ms == 0.0

    raw = {"raw": '{"fields": {"duration_ms": ""}, "duration_ms": null}', "labels": {"duration_ms": 0}}
    assert service._to_entry(raw).duration_ms == 0.0
    assert service._to_entry({}).duration_ms is None
