# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for the deploy dialog catalog filter."""

from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from tests.test_gateway_deployments_router import _assert_catalog_entries


def test_regression_catalog_entries_filter(client_as_cpi_admin: TestClient, mock_db_session: AsyncMock) -> None:
    entries = [
        ("validated", "ready", None),
        ("unvalidated", "draft", None),
        ("published", "published", None),
        ("deleted-ready", "ready", "2026-01-01"),
        ("deleted-published", "published", "2026-01-01"),
        ("deleted-legacy", "active", "2026-01-01"),
    ]
    _assert_catalog_entries(client_as_cpi_admin, mock_db_session, entries, ["published", "validated"])
