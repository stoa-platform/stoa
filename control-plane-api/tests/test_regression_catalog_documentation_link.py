# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""The catalog sync keeps a documentation link only if it is http(s): the Portal has a button for it."""

from unittest.mock import AsyncMock

import pytest

from src.services.catalog_sync_service import CatalogSyncService

FILES = {"openapi": "openapi.yaml"}


async def _synced(documentation: object, kubernetes_style: bool) -> dict:
    """Metadata stored for an API of the catalog that has this documentation."""
    api = {"name": "orders", "backend_url": "https://orders.example.com", "documentation": documentation}
    if kubernetes_style:
        api = {
            "apiVersion": "v1",
            "kind": "API",
            "metadata": {"name": "orders"},
            "spec": {"documentation": documentation},
        }
    db, git = AsyncMock(), AsyncMock()
    git.get_api_override.return_value = None
    await CatalogSyncService(db, git)._upsert_api("acme", "orders", api, None, "018656d6")
    return db.execute.call_args[0][0].compile().params["metadata"]


both_shapes = pytest.mark.parametrize("kubernetes_style", [False, True], ids=["flat", "kubernetes"])


@both_shapes
@pytest.mark.parametrize(
    "documentation", ["javascript:alert(1)", " JavaScript:alert(1)", "data:text/html,hello", "docs.example.com"]
)
async def test_regression_catalog_drops_a_documentation_link_that_is_not_http(
    documentation, kubernetes_style, caplog
) -> None:
    stored = await _synced(documentation, kubernetes_style)

    assert (stored["name"], "documentation" in stored) == ("orders", False)
    assert [record.getMessage() for record in caplog.records if record.levelname == "WARNING"] == [
        "API acme/orders: documentation link not synced, it must be an http or https URL"
    ]


@both_shapes
@pytest.mark.parametrize("documentation", ["https://docs.example.com/orders", FILES])
async def test_regression_catalog_keeps_http_documentation_and_file_names(documentation, kubernetes_style) -> None:
    assert (await _synced(documentation, kubernetes_style))["documentation"] == documentation
