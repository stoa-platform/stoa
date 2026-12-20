import hashlib
import json
from pathlib import Path

import pytest

from src.services.transfer_audit import CLOCK_SOURCE_NTP_UTC, TransferAuditJournal, load_events, verify_transfer_chain


@pytest.mark.parametrize("sep", ["\u0085", "\u2028", "\u2029"])
def test_regression_cab3152_jsonl_preserves_unicode_separators(tmp_path: Path, sep: str) -> None:
    journal = TransferAuditJournal("transfer", hashlib.sha256(b"sample").hexdigest(), clock_source=CLOCK_SOURCE_NTP_UTC)
    journal.append("deposit", {"size_bytes": len(b"sample"), "note": f"A{sep}B"})
    path = tmp_path / "journal.jsonl"
    path.write_text(journal.to_jsonl(), encoding="utf-8")

    events = load_events(path)
    assert events[0]["payload"]["note"] == f"A{sep}B"
    result = verify_transfer_chain(events)
    assert result.valid
    assert result.event_count == 1
    assert result.head_hash == journal.head_hash


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r"])
def test_regression_cab3152_jsonl_skips_blank_lines(tmp_path: Path, ending: str) -> None:
    path = tmp_path / "journal.jsonl"
    lines = ['{"note":"first"}', "", " \t", '{"note":"last"}']
    path.write_text(ending.join(lines), encoding="utf-8", newline="")
    assert load_events(path) == [{"note": "first"}, {"note": "last"}]


def test_regression_cab3152_json_array(tmp_path: Path) -> None:
    path = tmp_path / "journal.json"
    events = [{"note": "A\u2028B"}, {"note": "second"}]
    path.write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")
    assert load_events(path) == events
