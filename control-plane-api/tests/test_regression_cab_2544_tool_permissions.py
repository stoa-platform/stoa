# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for server-scoped tool permissions (CAB-2544)."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.routers import tenant_tool_permissions
from src.services.cache_service import TTLCache


@pytest.mark.asyncio
async def test_regression_cab_2544_scoped_missing_rule_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicit allow on one server must not grant the same tool on another."""
    server_a = uuid.uuid4()
    server_b = uuid.uuid4()
    cache = TTLCache()
    monkeypatch.setattr(tenant_tool_permissions, "_permission_cache", cache)
    await cache.set("tenant:acme", {(str(server_a), "tool_x"): True})

    async with AsyncSession() as db:
        assert await tenant_tool_permissions.check_tool_allowed("acme", "tool_x", db, server_a) is True
        assert await tenant_tool_permissions.check_tool_allowed("acme", "tool_x", db, server_b) is False
