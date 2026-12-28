# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for the inclusive SLA availability percentage range."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas" / "uac.schema.json"


@pytest.mark.parametrize(
    ("availability", "valid"),
    [(-1, False), (0, True), (99.95, True), (100, True), (101, False)],
)
def test_regression_sla_availability(availability: float, valid: bool) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    sla = schema["properties"]["spec"]["properties"]["sla"]
    validator = Draft202012Validator(sla)
    assert validator.is_valid({"availability": availability}) is valid
