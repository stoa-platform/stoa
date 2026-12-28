# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Add the generation counter of subscription snapshots (CAB-3221)."""

from alembic import op

revision = "114_subscription_snapshot_seq"
down_revision = "113_tool_permission_allowed"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A development database may already have it through metadata.create_all.
    op.execute("CREATE SEQUENCE IF NOT EXISTS subscription_snapshot_generation_seq AS bigint NO CYCLE")


def downgrade() -> None:
    op.execute("DROP SEQUENCE IF EXISTS subscription_snapshot_generation_seq")
