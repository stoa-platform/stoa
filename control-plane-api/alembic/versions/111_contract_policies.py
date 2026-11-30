# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Store gateway policies on contracts."""

import sqlalchemy as sa
from alembic import op

revision = "111_contract_policies"
down_revision = "110_tenant_uuid"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("contracts", sa.Column("policies", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("contracts", "policies")
