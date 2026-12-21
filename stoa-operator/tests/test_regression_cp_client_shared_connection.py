"""Regression tests for shared ControlPlaneClient connection lifecycle (CAB-3245)."""

import asyncio

import pytest
from src.cp_client import ControlPlaneClient


@pytest.fixture
def client():
    return ControlPlaneClient(base_url="http://localhost:8000", api_key="test-key")


@pytest.mark.asyncio
async def test_regression_cab_3245_concurrent_connect_reuses_client(client):
    async def connect_and_get():
        await client.connect()
        return client._client

    first, second = await asyncio.gather(connect_and_get(), connect_and_get())

    assert first is not None
    assert second is first
    assert client._client is first
    assert client._users == 2

    await client.close()
    await client.close()


@pytest.mark.asyncio
async def test_regression_cab_3245_first_close_keeps_client_accessible(client):
    await asyncio.gather(client.connect(), client.connect())
    shared = client._client
    assert shared is not None

    await client.close()

    assert client._client is not None
    assert client._client is shared
    assert client.client is shared
    assert not client.client.is_closed
    assert client._users == 1

    await client.close()


@pytest.mark.asyncio
async def test_regression_cab_3245_second_close_resets_client(client):
    await asyncio.gather(client.connect(), client.connect())

    await client.close()
    assert client._client is not None

    await client.close()
    assert client._client is None
    assert client._users == 0
    with pytest.raises(RuntimeError, match="not connected"):
        _ = client.client


@pytest.mark.asyncio
async def test_regression_cab_3245_extra_close_clamps_users_at_zero(client):
    await client.close()
    assert client._users == 0
    assert client._client is None

    await client.connect()
    assert client._users == 1
    assert client._client is not None

    await client.close()
    assert client._users == 0
    assert client._client is None
