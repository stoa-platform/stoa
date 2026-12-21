"""Regression tests for JSONL record boundaries (CAB-3200)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from run_bench import _load_jsonl  # noqa: E402


def test_regression_cab_3200_preserves_unicode_separators(tmp_path: Path) -> None:
    path = tmp_path / "prompts.jsonl"
    record = {"prompt": "first\u2028second\u2029third"}
    path.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")

    assert _load_jsonl(path) == [record]


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_regression_cab_3200_ignores_blank_lines(tmp_path: Path, newline: str) -> None:
    path = tmp_path / "prompts.jsonl"
    lines = ['{"id": 1}', "", " \t", '{"id": 2}']
    path.write_text(newline.join(lines), encoding="utf-8", newline="")

    assert _load_jsonl(path) == [{"id": 1}, {"id": 2}]


def test_regression_cab_3200_rejects_malformed_json(tmp_path: Path) -> None:
    path = tmp_path / "prompts.jsonl"
    path.write_text('{"id": 1}\n{"id": }\n', encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        _load_jsonl(path)
