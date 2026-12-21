# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import httpx
import pytest
from src.cp_client import ControlPlaneClient

BASE_URL = "http://localhost:8000"
URL = f"{BASE_URL}/v1/admin/gateways"
PAGE_TWO_URL = f"{URL}?page=2&page_size=50"
GATEWAYS = [{"name": f"gw-{i}"} for i in range(1, 52)]
FIRST_PAGE = {"items": GATEWAYS[:50], "total": 51, "page": 1, "page_size": 50}
SECOND_PAGE = {"items": GATEWAYS[50:], "total": 51, "page": 2, "page_size": 50}


@pytest.fixture
async def client():
    client = ControlPlaneClient(base_url=BASE_URL, api_key="")
    await client.connect()
    yield client
    await client.close()


def mock_two_pages(httpx_mock):
    httpx_mock.add_response(method="GET", url=URL, json=FIRST_PAGE)
    httpx_mock.add_response(method="GET", url=PAGE_TWO_URL, json=SECOND_PAGE)


async def test_regression_cab_3190_lists_all_gateways_in_order(client, httpx_mock):
    mock_two_pages(httpx_mock)

    gateways = await client.list_gateways()

    assert len(gateways) == 51
    assert gateways == GATEWAYS
    assert [str(req.url) for req in httpx_mock.get_requests()] == [URL, PAGE_TWO_URL]


@pytest.mark.parametrize(("name", "expected"), [("gw-51", GATEWAYS[-1]), ("missing", None)])
async def test_regression_cab_3190_lookup_across_pages(client, httpx_mock, name, expected):
    mock_two_pages(httpx_mock)
    assert await client.get_gateway_by_name(name) == expected


async def test_regression_cab_3190_single_page(client, httpx_mock):
    httpx_mock.add_response(method="GET", url=URL, json={**FIRST_PAGE, "total": 50})
    assert await client.list_gateways() == GATEWAYS[:50]
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.parametrize(
    "last_page",
    [
        {"items": [], "total": 3, "page_size": 1},
        {"items": GATEWAYS[1:2], "total": 3},
        {"items": GATEWAYS[1:2], "page_size": 1},
    ],
)
async def test_regression_cab_3190_stops_on_empty_or_no_metadata(client, httpx_mock, last_page):
    first = {"items": GATEWAYS[:1], "total": 3, "page": 1, "page_size": 1}
    httpx_mock.add_response(method="GET", url=URL, json=first)
    httpx_mock.add_response(method="GET", url=f"{URL}?page=2&page_size=1", json=last_page)
    assert await client.list_gateways() == first["items"] + last_page["items"]


async def test_regression_cab_3190_page_two_error_propagates(client, httpx_mock):
    httpx_mock.add_response(method="GET", url=URL, json=FIRST_PAGE)
    httpx_mock.add_response(method="GET", url=PAGE_TWO_URL, status_code=500)

    with pytest.raises(httpx.HTTPStatusError) as exc:
        await client.list_gateways()
    assert exc.value.response.status_code == 500
