"""Regression: `make demo` must pass on a gateway without decision evidence.

The payloads below are the /mcp/poc responses recorded from a gateway built from
main. They carry no decision_id, and the gateway writes no decision journal.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS.parent))
import demo  # noqa: E402

REFUND = {"amount_eur": 50, "currency": "EUR", "customer_id": "C-1042", "status": "simulated"}
ALLOWED = {"result": {"content": [{"text": json.dumps(REFUND), "type": "text"}], "isError": False}}
DENIED = {"error": {"code": -32003, "message": "Tool call rejected by role policy"}}
REVOKED = {"error": {"code": -32003, "message": "Chain revoked"}}


def child_messages() -> list[dict]:
    """Run the preview child against the recorded responses."""
    responses = [(200, None, body) for body in (ALLOWED, DENIED, DENIED, REVOKED)]

    def limits(*_args, trace, step, **_kwargs) -> None:
        demo.record(trace, step, 200)

    with (
        patch.object(demo, "DpopKey", Mock(return_value=Mock(jwk={}))),
        patch.object(demo, "receive", side_effect=[{"token": "fixture-token"}, {}]),
        patch.object(demo, "check_limits", side_effect=limits),
        patch.object(demo, "call_with_evidence", side_effect=responses),
        patch.object(demo, "emit") as emit,
    ):
        demo.child("http://stoa-gateway:8080", mode="preview")
    return [call.args[0] for call in emit.call_args_list]


def preview_trace() -> dict:
    _, first, last = child_messages()
    ok = [{"step": step, "http_status": 200} for step in ("bootstrap", "delegate", "revoke")]
    return {
        "steps": [*ok[:2], *first["trace"], ok[2], *last["trace"]],
        "first_refusal_epoch_ms": first["first_refusal_epoch_ms"],
    }


class PreviewWithoutJournalTests(unittest.TestCase):
    def verify(self, trace: dict, *, journal: bool = False) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "trace.json")
            path.write_text(json.dumps(trace), encoding="utf-8")
            args = [str(path), *([tmp] if journal else []), "0"]
            return subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "preview_demo.py"), "--preview", *args],
                capture_output=True, text=True, check=False,
            )

    def test_reports_outcomes_without_claiming_a_journal(self) -> None:
        result = self.verify(preview_trace())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("REFUSED"), 3)
        self.assertIn("JSON-RPC error -32003: Chain revoked", result.stdout)
        self.assertNotIn("decision_id", result.stdout)
        self.assertNotIn("ournal", result.stdout)

    def test_rejects_a_refund_that_should_have_been_refused(self) -> None:
        for index in (4, 5, 7):
            trace = preview_trace()
            step = trace["steps"][index]
            trace["steps"][index] = {"step": step["step"], "http_status": 200}
            with self.subTest(step=step["step"]):
                self.assertNotEqual(self.verify(trace).returncode, 0)

    def test_journal_check_still_requires_decision_ids(self) -> None:
        self.assertNotEqual(self.verify(preview_trace(), journal=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
