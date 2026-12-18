# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Require an explicit allowed value for tenant tool permissions."""

import sqlalchemy as sa
from alembic import op

revision = "113_tool_permission_allowed"
down_revision = "112_widen_tenant_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("tenant_tool_permissions", "allowed", existing_type=sa.Boolean(), server_default=None)


def downgrade() -> None:
    op.alter_column("tenant_tool_permissions", "allowed", existing_type=sa.Boolean(), server_default=sa.true())
