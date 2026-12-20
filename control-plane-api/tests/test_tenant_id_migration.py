"""Verify tenant ID widths, revision chaining, and the PostgreSQL downgrade guard."""

from io import StringIO
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

from src.models.catalog import APICatalog, MCPToolsCatalog
from src.models.chat_token_usage import ChatTokenUsage
from src.models.signed_certificate import SignedCertificate
from src.models.tenant import Tenant
from src.models.tenant_ca import TenantCA
from src.models.traces_db import PipelineTraceDB
from src.tenant_id import MAX_TENANT_ID_LENGTH

REVISION = "112_widen_tenant_id"
MODEL_COLUMNS = (
    (Tenant, "id", 64),
    (TenantCA, "tenant_id", 64),
    (SignedCertificate, "tenant_id", 64),
    (APICatalog, "tenant_id", 100),
    (MCPToolsCatalog, "tenant_id", 100),
    (ChatTokenUsage, "tenant_id", 100),
    (PipelineTraceDB, "tenant_id", 100),
)
OLD_WIDTHS = {model.__tablename__: (column, width) for model, column, width in MODEL_COLUMNS}
OLD_WIDTHS["mcp_error_snapshots"] = ("tenant_id", 100)


@pytest.fixture
def scripts() -> ScriptDirectory:
    return ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))


def test_tenant_id_migration_has_existing_parent_and_is_the_only_head(scripts):
    assert len(scripts.get_heads()) == 1
    parent = scripts.get_revision(REVISION).down_revision
    assert parent == "111_contract_policies"
    assert scripts.get_revision(parent).revision == parent


def test_model_widths_match_tenant_claim_limit():
    assert MAX_TENANT_ID_LENGTH == 128
    for model, column, _ in MODEL_COLUMNS:
        assert model.__table__.c[column].type.length == MAX_TENANT_ID_LENGTH


@pytest.mark.parametrize("direction", ["upgrade", "downgrade"])
def test_tenant_id_migration_sql(scripts, direction):
    output = StringIO()
    context = MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output})
    with Operations.context(context):
        getattr(scripts.get_revision(REVISION).module, direction)()
    sql = output.getvalue()

    alterations = [line for line in sql.splitlines() if line.startswith("ALTER TABLE ")]
    columns = OLD_WIDTHS.items() if direction == "upgrade" else reversed(OLD_WIDTHS.items())
    expected_alterations = []
    for table, (column, old_width) in columns:
        width = MAX_TENANT_ID_LENGTH if direction == "upgrade" else old_width
        expected_alterations.append(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE VARCHAR({width});")
    assert alterations == expected_alterations

    if direction == "downgrade":
        before_alterations, _, _ = sql.partition("ALTER TABLE ")
        lock, *guards = before_alterations.split("DO $migration$")
        assert lock.strip() == f"LOCK TABLE {', '.join(OLD_WIDTHS)} IN ACCESS EXCLUSIVE MODE;"
        assert len(guards) == len(OLD_WIDTHS)
        for guard, (table, (column, old_width)) in zip(guards, OLD_WIDTHS.items(), strict=True):
            expected_guard = (
                "BEGIN "  # noqa: S608
                f"IF EXISTS (SELECT 1 FROM {table} WHERE char_length({table}.{column}) > {old_width}) THEN "
                f"RAISE EXCEPTION 'Cannot downgrade {REVISION}: {table}.{column} "
                f"contains values longer than {old_width} characters'; "
                "END IF; END; $migration$;"
            )
            assert " ".join(guard.split()) == expected_guard
