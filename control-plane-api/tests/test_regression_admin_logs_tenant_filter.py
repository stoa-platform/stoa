# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from unittest.mock import Mock

import pytest

from src.core.pii import PIIMasker
from src.services.admin_logs_service import AdminLogsService
from src.services.loki_client import LokiClient


def test_regression_admin_logs_rejects_logql_injection_in_tenant_id() -> None:
    service = AdminLogsService(Mock(spec=LokiClient), PIIMasker())

    for tenant_id in ('acme" | level="error', r"acme\prod", ""):
        with pytest.raises(ValueError, match=r"^Invalid tenant_id filter$"):
            service._build_logql(service="all", level=None, search=None, tenant_id=tenant_id)

    query = service._build_logql(service="all", level=None, search=None, tenant_id="acme-prod_01")
    assert '| tenant_id="acme-prod_01"' in query
