"""Regression coverage for duplicate OpenAPI operation IDs (CAB-2747)."""

import json
from collections import Counter
from pathlib import Path

import pytest

from src.main import app

SNAPSHOT_PATH = Path(__file__).resolve().parents[1] / "openapi-snapshot.json"
HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


@pytest.mark.parametrize("source", ["live", "snapshot"])
def test_regression_cab_2747_openapi_operation_ids_are_unique(source: str) -> None:
    schema = app.openapi() if source == "live" else json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    operation_ids = Counter(
        operation["operationId"]
        for path_item in schema["paths"].values()
        for method, operation in path_item.items()
        if method in HTTP_METHODS
    )
    duplicates = sorted(operation_id for operation_id, count in operation_ids.items() if count > 1)
    assert not duplicates, f"Duplicate operation IDs in {source} schema: {duplicates}"
