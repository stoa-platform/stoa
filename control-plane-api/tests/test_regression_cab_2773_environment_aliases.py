# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression coverage for deployment environment filters."""

from src.services.environment_aliases import deployment_environment_aliases


def test_regression_cab_2773_legacy_production_filter_includes_both_storage_labels() -> None:
    assert deployment_environment_aliases(" PrOd ") == ("production", "prod")
