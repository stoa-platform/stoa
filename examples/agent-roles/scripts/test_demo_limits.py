"""Exercise the refund preview against the native limits response format."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import demo


class DemoLimitsTests(unittest.TestCase):
    def test_child_requests_native_limits_and_checks_signed_role(self) -> None:
        view = {
            "role": "refund_operator",
            "issued_policy_version": 1,
            "policy_version": 1,
            "allowed_tools": ["refunds_create", "stoa_security"],
            "argument_constraints": {
                "refunds_create": {
                    "amount_eur": [
                        {"type": "max_number", "max": 500},
                        {"type": "max_number", "max": 50},
                    ],
                    "currency": [{"type": "allowed_values", "values": ["EUR"]}],
                    "customer_id": [{"type": "allowed_values", "values": ["C-1042"]}],
                },
            },
            "budgets": {"chain_remaining": 2, "caller_remaining": 3},
        }
        url, key, token = "http://stoa-gateway:8080/mcp/poc", object(), "fixture-token"
        for role in ("refund_operator", "reader"):
            with self.subTest(role=role):
                response = {**view, "role": role}
                payload = {
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(response)}],
                        "structuredContent": response,
                        "isError": False,
                    },
                }
                trace: list[dict] = []
                with patch.object(demo, "call", return_value=(200, "no-store", payload)) as call:
                    kwargs = {
                        "amount": 50, "customer": "C-1042", "chain": 2, "caller": 3,
                        "trace": trace, "step": "child_limits",
                    }
                    if role == "refund_operator":
                        self.assertEqual(demo.check_limits(url, key, token, **kwargs), view)
                        self.assertEqual(trace, [{"step": "child_limits", "http_status": 200}])
                    else:
                        with self.assertRaisesRegex(AssertionError, "Unexpected signed role"):
                            demo.check_limits(url, key, token, **kwargs)
                        self.assertEqual(trace, [])
                call.assert_called_once_with(
                    url, key, token, "stoa_security", {"action": "get_my_limits"}
                )
