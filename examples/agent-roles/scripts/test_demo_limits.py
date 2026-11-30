"""Exercise the refund preview against the native limits response format."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import relay_smoke

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import demo


class DemoLimitsTests(unittest.TestCase):
    def limits_view(self, customer: str | None) -> dict:
        constraints = {
            "amount_eur": [{"type": "max_number", "max": 500}],
            "currency": [{"type": "allowed_values", "values": ["EUR"]}],
        }
        if customer is not None:
            constraints["amount_eur"].append({"type": "max_number", "max": 50})
            constraints["customer_id"] = [{"type": "allowed_values", "values": [customer]}]
        return {
            "role": "refund_operator",
            "issued_policy_version": 1,
            "policy_version": 1,
            "allowed_tools": ["refunds_create", "stoa_security"],
            "argument_constraints": {"refunds_create": constraints},
            "budgets": {"chain_remaining": 2, "caller_remaining": 3},
        }

    def limits_payload(self, view: dict) -> dict:
        return {
            "result": {
                "content": [{"type": "text", "text": json.dumps(view)}],
                "structuredContent": view,
                "isError": False,
            },
        }

    def test_parent_and_child_request_native_limits(self) -> None:
        url, key, token = "http://stoa-gateway:8080/mcp/poc", object(), "fixture-token"
        for step, amount, customer in (("parent_limits", 500, None), ("child_limits", 50, "C-1042")):
            with self.subTest(step=step):
                view = self.limits_view(customer)
                payload = self.limits_payload(view)
                trace: list[dict] = []
                with patch.object(demo, "call", return_value=(200, "no-store", payload)) as call:
                    actual = demo.check_limits(
                        url, key, token, amount=amount, customer=customer, chain=2, caller=3,
                        trace=trace, step=step,
                    )
                self.assertEqual(actual, view)
                self.assertEqual(trace, [{"step": step, "http_status": 200}])
                call.assert_called_once_with(
                    url, key, token, "stoa_security", {"action": "get_my_limits"}
                )

    def test_wrong_signed_role_does_not_record_success(self) -> None:
        view = {**self.limits_view("C-1042"), "role": "reader"}
        trace: list[dict] = []
        with patch.object(demo, "call", return_value=(200, "no-store", self.limits_payload(view))):
            with self.assertRaisesRegex(AssertionError, "Unexpected signed role"):
                demo.check_limits(
                    "http://stoa-gateway:8080/mcp/poc", object(), "fixture-token",
                    amount=50, customer="C-1042", chain=2, caller=3, trace=trace, step="child_limits",
                )
        self.assertEqual(trace, [])

    def test_relay_checks_native_limits(self) -> None:
        view = self.limits_view("C-1042")
        view["budgets"] = {"chain_remaining": 1, "caller_remaining": 2}
        client = Mock(spec=relay_smoke.McpStdioClient)
        client.tools_call.return_value = self.limits_payload(view)
        actual = relay_smoke.check_limits(
            client, amount=50, customer="C-1042", chain=1, caller=2, label="child",
        )
        self.assertEqual(actual, view)
        client.tools_call.assert_called_once_with("stoa_security", {"action": "get_my_limits"})
