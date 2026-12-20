# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for deployment environment aliases."""

import pytest

from src.services.environment_aliases import (
    deployment_environment_aliases,
    deployment_environment_matches,
    normalize_deployment_environment,
    unique_environment_aliases,
)


class ProductionLabel:
    def __str__(self) -> str:
        return "prod"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("", None),
        ("  ", None),
        ("PROD", "production"),
        (" Production ", "production"),
        ("development", "dev"),
        ("stage", "staging"),
        ("qa", "qa"),
        pytest.param(ProductionLabel(), "production", id="non-string-label"),
    ],
)
def test_normalize_deployment_environment(value: object, expected: str | None) -> None:
    assert normalize_deployment_environment(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("dev", ("dev", "development")),
        ("staging", ("staging", "stage")),
        ("production", ("production", "prod")),
        ("qa", ("qa",)),
        (None, ()),
    ],
)
def test_deployment_environment_aliases(value: str | None, expected: tuple[str, ...]) -> None:
    assert deployment_environment_aliases(value) == expected


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("prod", "production", True),
        ("PROD", "production", True),
        ("dev", "production", False),
        pytest.param(None, None, True, id="two-missing-environments-match"),
    ],
)
def test_deployment_environment_matches(left: str | None, right: str | None, expected: bool) -> None:
    assert deployment_environment_matches(left, right) is expected


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["prod", "production", "dev"], ("production", "prod", "dev", "development")),
        ([], ()),
    ],
)
def test_unique_environment_aliases(values: list[str], expected: tuple[str, ...]) -> None:
    assert unique_environment_aliases(values) == expected
