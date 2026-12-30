# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine


@pytest.mark.parametrize(
    ("migration_name", "table"),
    [
        ("048_seed_chat_completions_api", "api_catalog"),
        ("057_seed_gateway_instances", "gateway_instances"),
        ("074_seed_realdata_apis", "api_catalog"),
        ("075_seed_traffic_seeder_apis", "api_catalog"),
        ("079_update_gateway_dns_urls", "gateway_instances"),
    ],
)
@pytest.mark.parametrize(
    ("profile", "seed_expected"),
    [
        (None, False),
        ("none", False),
        ("NONE", False),
        ("full", True),
        ("FuLl", True),
        ("custom", False),
        ("", False),
        (" full ", False),
    ],
    ids=["unset", "none", "uppercase-none", "full", "mixed-case", "custom", "empty", "padded"],
)
def test_regression_cab3319_only_full_inserts_examples(
    monkeypatch: pytest.MonkeyPatch, migration_name: str, table: str, profile: str | None, seed_expected: bool
) -> None:
    monkeypatch.delenv("STOA_DB_SEED_PROFILE", raising=False)
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / f"{migration_name}.py"
    spec = spec_from_file_location(migration_name, path)
    assert spec is not None and spec.loader is not None
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)

    connection = Mock(spec=Connection)
    get_bind = Mock(return_value=connection)
    monkeypatch.setattr(migration.op, "get_bind", get_bind)
    if profile is not None:
        monkeypatch.setenv("STOA_DB_SEED_PROFILE", profile)

    migration.upgrade()

    statements = [str(call.args[0]).lstrip().lower() for call in connection.execute.call_args_list]
    assert not any(statement.startswith(("delete", "truncate")) for statement in statements)
    inserted = [statement for statement in statements if statement.startswith("insert")]
    assert any(statement.startswith(f"insert into {table}") for statement in inserted) is seed_expected
    expected = {"048": 3, "057": 5}.get(migration_name[:3], 6)
    assert len(inserted) == (expected if seed_expected else 0)
    if migration_name.startswith("079"):
        updates = [s for s in statements if s.startswith("update gateway_instances")]
        assert len(updates) == len(migration.URL_UPDATES) > 0


SEEDED_TABLES = ("api_catalog", "gateway_instances", "plans", "gateway_deployments", "api_gateway_assignments")


def _alembic_upgrade(url: str, profile: str | None, revision: str = "head", command: str = "upgrade") -> None:
    env = os.environ | {"DATABASE_URL": url}
    if profile is None:
        env.pop("STOA_DB_SEED_PROFILE", None)
    else:
        env["STOA_DB_SEED_PROFILE"] = profile
    subprocess.run(  # noqa: S603 - Fixed command.
        [sys.executable, "-m", "alembic", command, revision],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        check=True,
        capture_output=True,
    )


@pytest.fixture
async def empty_database() -> AsyncIterator[str]:
    """Create a database of its own: the migrations need an empty one."""
    url = make_url(os.environ["DATABASE_URL"])
    name = f"seed_profile_{uuid4().hex}"
    admin = create_async_engine(url, isolation_level="AUTOCOMMIT")
    async with admin.connect() as connection:
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield url.set(database=name).render_as_string(hide_password=False)
    finally:
        async with admin.connect() as connection:
            await connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        await admin.dispose()


async def _count_rows(connection: AsyncConnection) -> dict[str, int]:
    return {
        table: await connection.scalar(text(f"SELECT count(*) FROM {table}"))  # noqa: S608 - Fixed table names.
        for table in SEEDED_TABLES
    }


@pytest.mark.integration
@pytest.mark.parametrize("profile", [None, "none", "full"])
async def test_regression_cab3319_seed_profile_on_an_empty_database(empty_database: str, profile: str | None) -> None:
    _alembic_upgrade(empty_database, profile)
    engine = create_async_engine(empty_database)
    async with engine.connect() as connection:
        rows = await _count_rows(connection)
    await engine.dispose()
    if profile != "full":
        assert rows == dict.fromkeys(SEEDED_TABLES, 0)
    else:
        assert rows["api_catalog"] == 13
        assert rows["gateway_instances"] == 11


@pytest.mark.integration
@pytest.mark.parametrize("profile", [None, "none"])
async def test_regression_cab3319_keeps_existing_rows(empty_database: str, profile: str | None) -> None:
    """An existing database keeps its own API and gateway, and still gets the URL corrections."""
    _alembic_upgrade(empty_database, profile, "073_chat_source")
    engine = create_async_engine(empty_database)
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "INSERT INTO api_catalog (id, tenant_id, api_id, metadata) "
                "VALUES (gen_random_uuid(), 'acme', 'orders', '{}')"
            )
        )
        await connection.execute(
            text(
                "INSERT INTO gateway_instances (id, name, display_name, gateway_type, environment, base_url) "
                "VALUES (gen_random_uuid(), 'kong-vps', 'Kong', 'kong', 'production', 'http://198.51.100.10:8001')"
            )
        )
    _alembic_upgrade(empty_database, profile)
    async with engine.connect() as connection:
        rows = await _count_rows(connection)
        assert (rows["api_catalog"], rows["gateway_instances"]) == (1, 1)
        assert await connection.scalar(text("SELECT base_url FROM gateway_instances")) == "https://kong.gostoa.dev"
    await engine.dispose()


@pytest.mark.integration
async def test_regression_079_downgrade_keeps_the_gateways_in_use(empty_database: str) -> None:
    """A rollback removes the untouched seeds only, and never writes a documentation address."""
    _alembic_upgrade(empty_database, "none", "078_create_signed_certificates")
    engine = create_async_engine(empty_database)
    insert = text(
        "INSERT INTO gateway_instances (id, name, display_name, gateway_type, environment, base_url) "
        "VALUES (gen_random_uuid(), :name, :name, 'kong', 'production', :url)"
    )
    async with engine.begin() as connection:
        await connection.execute(insert, {"name": "kong-vps", "url": "http://kong.internal.test:8001"})
        # The upgrade skips this name: the row belongs to the user.
        await connection.execute(insert, {"name": "link-kong", "url": "http://link.internal.test:9200"})
    _alembic_upgrade(empty_database, "full", "079_update_gateway_dns_urls")

    async with engine.begin() as connection:
        await connection.execute(
            text("UPDATE gateway_instances SET base_url = 'https://edited.test' WHERE name = 'kong-vps'")
        )
        # An agent reported its health, and an API is deployed on another seeded gateway.
        await connection.execute(
            text("UPDATE gateway_instances SET last_health_check = NOW() WHERE name = 'connect-kong'")
        )
        await connection.execute(
            text(
                "WITH api AS (INSERT INTO api_catalog (id, tenant_id, api_id, metadata) "
                "VALUES (gen_random_uuid(), 'acme', 'orders', '{}') RETURNING id) "
                "INSERT INTO gateway_deployments (id, api_catalog_id, gateway_instance_id, desired_state, desired_at) "
                "SELECT gen_random_uuid(), api.id, gw.id, '{}', NOW() FROM api, gateway_instances gw "
                "WHERE gw.name = 'connect-gravitee'"
            )
        )
    _alembic_upgrade(empty_database, "full", "078_create_signed_certificates", command="downgrade")

    async with engine.connect() as connection:
        rows = await connection.execute(text("SELECT name, base_url FROM gateway_instances"))
        assert dict(rows.tuples().all()) == {
            "kong-vps": "https://edited.test",
            "link-kong": "http://link.internal.test:9200",
            "connect-kong": "https://connect-kong.gostoa.dev",
            "connect-gravitee": "https://connect-gravitee.gostoa.dev",
        }
        assert await connection.scalar(text("SELECT count(*) FROM gateway_deployments")) == 1

    # The migration can run again.
    _alembic_upgrade(empty_database, "full", "079_update_gateway_dns_urls")
    async with engine.connect() as connection:
        assert await connection.scalar(text("SELECT count(*) FROM gateway_instances")) == 7
    await engine.dispose()


@pytest.mark.integration
async def test_regression_cab3319_removing_profile_keeps_previously_seeded_rows(empty_database: str) -> None:
    engine = create_async_engine(empty_database)

    async def contents() -> dict[str, list[str]]:
        async with engine.connect() as conn:
            snapshot = {}
            for table in ("api_catalog", "gateway_instances", "plans"):
                query = text(f"SELECT to_jsonb(t)::text FROM {table} t ORDER BY id")  # noqa: S608 - Fixed tables.
                snapshot[table] = list(await conn.scalars(query))
            return snapshot

    try:
        _alembic_upgrade(empty_database, "full", "113_tool_permission_allowed")
        before = await contents()
        assert len(before["api_catalog"]) == 13
        assert len(before["gateway_instances"]) == 11
        _alembic_upgrade(empty_database, None)
        assert await contents() == before
        _alembic_upgrade(empty_database, None, "113_tool_permission_allowed", command="downgrade")
        assert await contents() == before
    finally:
        await engine.dispose()
