# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock

import pytest
from sqlalchemy.engine import Connection


@pytest.mark.parametrize(
    ("migration_name", "table"),
    [
        ("057_seed_gateway_instances", "gateway_instances"),
        ("075_seed_traffic_seeder_apis", "api_catalog"),
    ],
)
@pytest.mark.parametrize(
    ("profile", "seed_expected"),
    [(None, True), ("none", False), ("NONE", False), ("full", True), ("custom", True), ("", True)],
    ids=["unset", "none", "uppercase-none", "full", "custom", "empty"],
)
def test_regression_alembic_seed_profile(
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

    if seed_expected:
        assert any(
            str(call.args[0]).lstrip().lower().startswith(f"insert into {table}")
            for call in connection.execute.call_args_list
        )
    else:
        assert connection.execute.call_count == 0
        get_bind.assert_not_called()
