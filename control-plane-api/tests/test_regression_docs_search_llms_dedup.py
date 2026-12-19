import asyncio
from unittest.mock import patch

from src.routers.docs_search import DocsSearchService


def test_regression_docs_search_llms_dedup():
    service = DocsSearchService()
    entries = [
        {"title": "Setup guide", "url": "https://docs.example.com/setup/"},
        {"title": "Setup guide copy", "url": "https://docs.example.com/setup"},
        {"title": "Usage guide", "url": "https://docs.example.com/usage"},
    ]

    with (
        patch.object(service, "_algolia_search", return_value=[]),
        patch.object(service, "_load_llms_txt", return_value=entries),
    ):
        response = asyncio.run(service.search("guide", limit=2))

    assert [(result.title, result.url) for result in response.results] == [
        ("Setup guide", "https://docs.example.com/setup"),
        ("Usage guide", "https://docs.example.com/usage"),
    ]
