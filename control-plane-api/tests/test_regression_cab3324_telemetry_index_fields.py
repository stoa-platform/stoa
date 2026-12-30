"""Gateway log indexes declare exact-match identifiers before the first entry."""

import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from opensearchpy import AsyncOpenSearch

from src.opensearch.log_writer import LogWriter

INDEX = "stoa-gw-kong-acme-2026.12.30"
EXACT = {"tenant_id": {"type": "keyword"}, "gateway_type": {"type": "keyword"}}


class FakeOpenSearch:
    """Answers like OpenSearch: an unknown index gets text fields on its first document."""

    def __init__(self, **indexes) -> None:
        self.indexes: dict[str, dict] = indexes
        self.documents: list[tuple[str, dict]] = []
        self.calls: list[str] = []
        self.status = 200

    async def handle(self, request: web.Request) -> web.Response:
        path = request.path.strip("/")
        self.calls.append(f"{request.method} {path}")
        if self.status != 200:
            return web.json_response({"error": {"type": "unavailable"}, "status": self.status}, status=self.status)
        if path == "_bulk":
            lines = [json.loads(line) for line in (await request.text()).splitlines()]
            for action, document in zip(lines[::2], lines[1::2], strict=True):
                name = action["index"]["_index"]
                self.indexes.setdefault(name, {field: {"type": "text"} for field in EXACT})
                self.documents.append((name, document))
            return web.json_response({"errors": False, "items": []})
        name = path.split("/")[0]
        fields = (await request.json()).get("mappings", {}).get("properties") if path == name else None
        if fields is not None:
            if name in self.indexes:
                error = {"type": "resource_already_exists_exception"}
                return web.json_response({"error": error, "status": 400}, status=400)
            self.indexes[name] = fields
        else:
            wanted = (await request.json())["properties"]
            if any(self.indexes[name].get(field, kind) != kind for field, kind in wanted.items()):
                error = {"type": "illegal_argument_exception"}
                return web.json_response({"error": error, "status": 400}, status=400)
            self.indexes[name].update(wanted)
        return web.json_response({"acknowledged": True})


async def _write(fake: FakeOpenSearch, *tenants: str, writer: LogWriter | None = None) -> LogWriter:
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", fake.handle)
    async with TestServer(app) as server:
        client = AsyncOpenSearch(hosts=[str(server.make_url("/"))], max_retries=0)
        try:
            writer = writer or LogWriter()
            writer.set_client(client)
            day = "2026-12-30T08:00:00+00:00"
            await writer.add([{"gateway_type": "kong", "tenant_id": tenant, "timestamp": day} for tenant in tenants])
            await writer.flush()
        finally:
            await client.close()
    return writer


@pytest.mark.asyncio
async def test_regression_cab3324_fields_are_declared_before_the_first_entry() -> None:
    fake = FakeOpenSearch()
    await _write(fake, "acme", "acme", "Acme")
    assert fake.indexes == {INDEX: EXACT, "stoa-gw-kong-platform-2026.12.30": EXACT}
    assert [document["tenant_id"] for _, document in fake.documents] == ["acme", "acme", "Acme"]


@pytest.mark.asyncio
async def test_regression_cab3324_an_existing_index_gets_the_missing_fields() -> None:
    fake = FakeOpenSearch(**{INDEX: {"status": {"type": "integer"}}})
    writer = await _write(fake, "acme")
    await _write(fake, "acme", writer=writer)
    assert fake.indexes[INDEX] == {"status": {"type": "integer"}, **EXACT}
    # Declared once: the second write goes straight to the bulk call.
    assert [call.split()[1] for call in fake.calls] == [INDEX, f"{INDEX}/_mapping", "_bulk", "_bulk"]


@pytest.mark.asyncio
async def test_regression_cab3324_an_index_with_other_types_gets_no_entry(caplog) -> None:
    fake = FakeOpenSearch(**{INDEX: {"tenant_id": {"type": "text"}}})
    writer = await _write(fake, "acme", "other")
    assert [name for name, _ in fake.documents] == ["stoa-gw-kong-other-2026.12.30"]
    assert writer.buffer_count() == 0
    assert INDEX in caplog.text


@pytest.mark.asyncio
async def test_regression_cab3324_entries_wait_while_fields_cannot_be_declared() -> None:
    fake = FakeOpenSearch()
    fake.status = 503
    writer = await _write(fake, "acme")
    assert fake.documents == []
    assert writer.buffer_count() == 1
    fake.status = 200
    await _write(fake, "acme", writer=writer)
    assert len(fake.documents) == 2
    assert fake.indexes == {INDEX: EXACT}
