# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from tests.test_spec_cab_2214_phase60 import (
    test_spec_ac8_phase66_smoke_fixtures_are_committed_and_synthetic_only as ac8_spec,
)


def test_regression_cab_2782_ac8_runs_in_the_api_suite() -> None:
    marks = getattr(ac8_spec, "pytestmark", ())
    assert all(mark.name not in {"skip", "skipif"} for mark in marks), "AC8 must run in the control-plane API suite"
