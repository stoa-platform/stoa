# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Record the gateway that provisioned a subscription's application."""

import sqlalchemy as sa
from alembic import op

revision = "115_subscription_gateway"
down_revision = "114_subscription_snapshot_seq"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Historical app IDs are gateway-local. The current primary is not evidence
    # of ownership, and deleting a gateway must not erase the original binding.
    op.add_column("subscriptions", sa.Column("provisioned_gateway_id", sa.UUID(), nullable=True))


def downgrade() -> None:
    op.drop_column("subscriptions", "provisioned_gateway_id")
