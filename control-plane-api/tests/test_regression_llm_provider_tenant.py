# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Verify tenant ownership when deleting an LLM provider."""

import logging
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.auth import User, get_current_user
from src.database import get_db
from src.models.llm_budget import LlmProvider
from src.routers.llm_budget import router


@pytest.fixture
async def provider_db() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(LlmProvider.__table__.create)
        async with AsyncSession(engine) as session:
            yield session
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    ("tenant", "owner", "expected_status"),
    [
        pytest.param("acme", "acme", 204, id="same-tenant"),
        pytest.param("acme", "other", 404, id="other-owner"),
        pytest.param("acme", None, 404, id="missing"),
        pytest.param("other", "other", 403, id="other-tenant-path"),
    ],
)
async def test_regression_llm_provider_tenant_delete(
    provider_db: AsyncSession,
    mock_user_tenant_admin: User,
    caplog: pytest.LogCaptureFixture,
    tenant: str,
    owner: str | None,
    expected_status: int,
) -> None:
    provider_id = uuid4()
    if owner is not None:
        provider_db.add(LlmProvider(id=provider_id, tenant_id=owner, provider_name="test"))
        await provider_db.commit()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: mock_user_tenant_admin
    app.dependency_overrides[get_db] = lambda: provider_db
    with caplog.at_level(logging.INFO):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.delete(f"/v1/tenants/{tenant}/llm/providers/{provider_id}")

    assert response.status_code == expected_status
    if expected_status == 404:
        assert response.json() == {"detail": "Provider not found"}
    if expected_status == 204:
        assert f"Deleted LLM provider {provider_id} by {mock_user_tenant_admin.id}" in caplog.messages
        # Discard any uncommitted changes so a flush alone cannot pass the test.
        await provider_db.rollback()
    else:
        assert "Deleted LLM provider" not in caplog.text

    remaining_owner = await provider_db.scalar(select(LlmProvider.tenant_id).where(LlmProvider.id == provider_id))
    assert remaining_owner == (None if expected_status == 204 else owner)
