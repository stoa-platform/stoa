# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression name for the strict AT-4 and AT-5 demo smoke checks."""

import importlib


def test_regression_strict_at5_cases_are_defined():
    cases = importlib.import_module("test_demo_smoke_strict_at5")
    assert callable(cases.test_at5_depends_on_at4_and_logged_request_id)
