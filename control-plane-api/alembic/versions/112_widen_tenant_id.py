# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Allow tenant identifiers up to the signed claim length limit."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "112_widen_tenant_id"
down_revision = "111_contract_policies"
branch_labels = None
depends_on = None

# Keep the historical widths here so this revision can be replayed independently.
_TENANT_COLUMNS = (
    ("tenants", "id", 64),
    ("tenant_cas", "tenant_id", 64),
    ("signed_certificates", "tenant_id", 64),
    ("api_catalog", "tenant_id", 100),
    ("mcp_tools_catalog", "tenant_id", 100),
    ("chat_token_usage", "tenant_id", 100),
    ("pipeline_traces", "tenant_id", 100),
    ("mcp_error_snapshots", "tenant_id", 100),
)


def upgrade() -> None:
    for table, column, old_length in _TENANT_COLUMNS:
        op.alter_column(table, column, existing_type=sa.String(old_length), type_=sa.String(128))


def downgrade() -> None:
    # Hold the ALTER COLUMN locks through validation so concurrent writes cannot race it.
    tables = ", ".join(table for table, _, _ in _TENANT_COLUMNS)
    op.execute(f"LOCK TABLE {tables} IN ACCESS EXCLUSIVE MODE")
    dialect = postgresql.dialect()
    for table, column, old_length in _TENANT_COLUMNS:
        tenant_table = sa.table(table, sa.column(column))
        oversized_ids = (
            sa.select(1).select_from(tenant_table).where(sa.func.char_length(tenant_table.c[column]) > old_length)
        )
        condition = oversized_ids.exists().compile(dialect=dialect, compile_kwargs={"literal_binds": True})
        op.execute(
            f"""
            DO $migration$
            BEGIN
                IF {condition} THEN
                    RAISE EXCEPTION 'Cannot downgrade 112_widen_tenant_id: {table}.{column} contains values longer than {old_length} characters';
                END IF;
            END;
            $migration$
            """
        )
    for table, column, old_length in reversed(_TENANT_COLUMNS):
        op.alter_column(table, column, existing_type=sa.String(128), type_=sa.String(old_length))
