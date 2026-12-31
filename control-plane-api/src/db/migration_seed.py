# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Shared by historical revisions. Keep independent of application settings."""

import os


def sample_data_enabled() -> bool:
    """Only an explicit full profile opts into Alembic sample data."""
    return os.environ.get("STOA_DB_SEED_PROFILE", "").lower() == "full"
