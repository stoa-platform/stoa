import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

if __package__:
    from . import runner, server
else:
    import runner
    import server


class BenchmarkTests(unittest.TestCase):
    def test_catalog_and_deterministic_calls(self):
        request = {"jsonrpc": "2.0", "id": 7, "method": "tools/list"}
        catalog = server.handle(request)
        self.assertEqual(catalog, server.handle(request))
        tools = catalog["result"]["tools"]
        self.assertEqual(len(tools), 32)
        self.assertEqual({tool["name"] for tool in tools}, set(runner.CASES))
        self.assertEqual(len(runner.CASES), 32)
        for tool in tools:
            with self.subTest(name=tool["name"]):
                self.assertEqual(tool["inputSchema"]["type"], "object")
                params = {"name": tool["name"], "arguments": {"tenant": "sample"}}
                call = dict(request, method="tools/call", params=params)
                reply = server.handle(call)
                self.assertEqual(reply, server.handle(call))
                self.assertEqual(reply["id"], 7)
                content = reply["result"]["content"][0]
                self.assertEqual(content["type"], "text")
                self.assertEqual(json.loads(content["text"])["tenant"], "sample")

    def test_rpc_errors(self):
        request = {"jsonrpc": "2.0", "id": "test", "method": "tools/call"}
        for params in ({"name": "unknown"}, {"name": "billing_invoice", "arguments": []}):
            reply = server.handle(dict(request, params=params))
            self.assertEqual(reply["error"]["code"], -32602)
        self.assertEqual(server.handle(dict(request, method="other"))["error"]["code"], -32601)

    def test_metrics_and_utf8(self):
        rows = [
            {"latency_ms": i, "correct": i <= 15, "error": i == 2, "payload_bytes": i}
            for i in range(20, 0, -1)
        ]
        stats = runner.summarize(rows)
        self.assertEqual(stats["p50_ms"], 10)
        self.assertEqual(stats["p95_ms"], 19)
        self.assertEqual(stats["accuracy"], 0.75)
        self.assertEqual(stats["error_rate"], 0.05)
        self.assertEqual(stats["total_payload_bytes"], 210)
        self.assertEqual(runner.encode({"unit": "µs"}), '{"unit":"µs"}'.encode())

    def test_step_counts_both_exchanges_and_scores_independently(self):
        messages = []

        def capture(request):
            reply = server.handle(request)
            messages.extend([request, reply])
            return reply

        row = runner.step(capture, "Show the billing invoice", "catalog_items")
        self.assertFalse(row["correct"])
        self.assertFalse(row["error"])
        self.assertEqual(row["selected"], "billing_invoice")
        self.assertEqual([msg["method"] for msg in messages[::2]], ["tools/list", "tools/call"])
        size = sum(len(json.dumps(m, separators=(",", ":")).encode()) for m in messages)
        self.assertEqual(row["payload_bytes"], size)

    def test_gateway_filters_by_subject(self):
        def narrow(request):
            return runner.gateway(request, 1)

        for expected in ("catalog_categories", "tokens_usage"):
            row = runner.step(narrow, runner.CASES[expected], expected)
            self.assertEqual(row["tool_count"], 1)
            self.assertEqual(row["selected"], expected)
            self.assertFalse(row["error"])

    def test_failed_call_keeps_correct_selection(self):
        def invalid_arguments(request):
            if request["method"] == "tools/call":
                request["params"]["arguments"] = {"tenant": ""}
            return server.handle(request)

        row = runner.step(invalid_arguments, "Show the billing invoice", "billing_invoice")
        self.assertTrue(row["correct"])
        self.assertTrue(row["error"])

    def test_cli_exports_matching_samples(self):
        script = Path(__file__).with_name("runner.py")
        with tempfile.TemporaryDirectory(dir=script.parent) as tmp:
            out = Path(tmp) / "results"
            command = [
                sys.executable,
                str(script),
                "--output-dir",
                str(out),
                "--iterations",
                "2",
                "--gateway-size",
                "3",
            ]
            result = subprocess.run(command, check=True, capture_output=True, text=True)
            data = json.loads((out / "results.json").read_text())
            self.assertEqual(data["summary"], json.loads(result.stdout))
            with (out / "results.csv").open(newline="") as stream:
                csv_rows = list(csv.DictReader(stream))
            self.assertEqual(
                csv_rows, [{k: str(v) for k, v in row.items()} for row in data["rows"]]
            )
            for mode, count in (("direct", 32), ("gateway", 3)):
                rows = [row for row in data["rows"] if row["mode"] == mode]
                self.assertEqual([row["expected"] for row in rows], list(runner.CASES) * 2)
                self.assertTrue(all(row["tool_count"] == count for row in rows))
                self.assertEqual(data["summary"][mode], runner.summarize(rows))
                self.assertEqual(data["summary"][mode]["error_rate"], 0)
