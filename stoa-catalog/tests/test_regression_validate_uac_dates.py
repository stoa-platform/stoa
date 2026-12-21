# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for CAB-3253: unquoted ISO dates in validate-uac.py."""

import datetime
import importlib.util
from pathlib import Path

import pytest
import yaml

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "validate-uac.py"


def _load_validate_uac():
    spec = importlib.util.spec_from_file_location("validate_uac", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_regression_cab_3253_unquoted_iso_date_validates(tmp_path: Path) -> None:
    module = _load_validate_uac()
    uac_file = tmp_path / "uac.yaml"
    uac_file.write_text(
        "\n".join(
            [
                "apiVersion: stoa.io/v1",
                "kind: UniversalAPIContract",
                "metadata:",
                "  name: test-tenant",
                "  tier: starter",
                "  created: 2026-02-06",
                "spec:",
                "  classifications: {}",
                "  security: {}",
                "  rateLimits: {}",
                "  quotas: {}",
                "  observability: {}",
                "  sla: {}",
                "  features: {}",
                "  networking: {}",
                "",
            ]
        ),
        encoding="utf-8",
    )

    is_valid, message = module.validate_uac(str(uac_file))
    assert is_valid is True, message

    # Ensure yaml.SafeLoader was not mutated in place.
    assert isinstance(yaml.safe_load("created: 2026-02-06")["created"], datetime.date)


def test_regression_cab_3253_loader_rejects_python_tags() -> None:
    module = _load_validate_uac()
    with pytest.raises(yaml.constructor.ConstructorError):
        yaml.load(
            "!!python/object/apply:os.system [echo]",
            Loader=module._StringDateLoader,
        )
