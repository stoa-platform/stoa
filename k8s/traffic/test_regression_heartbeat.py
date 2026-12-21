# regression for CAB-3271
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from requests.exceptions import ChunkedEncodingError, InvalidURL, TooManyRedirects

spec = importlib.util.spec_from_file_location("heartbeat", Path(__file__).with_name("heartbeat.py"))
heartbeat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(heartbeat)


class HeartbeatRegressionTests(unittest.TestCase):
    def assert_request_failure(self, error):
        with (
            patch.object(heartbeat.requests, "request", side_effect=error),
            patch.object(heartbeat.time, "monotonic", side_effect=[0, 0.125]),
        ):
            result = heartbeat.make_request("GET", "https://example.test", "health", "demo")

        self.assertEqual(
            result,
            {
                "name": "health",
                "status": 0,
                "duration_ms": 125.0,
                "tenant": "demo",
                "ok": False,
                "error": type(error).__name__,
            },
        )

    def test_regression_cab_3271_chunked_encoding_error(self):
        self.assert_request_failure(ChunkedEncodingError())

    def test_regression_cab_3271_too_many_redirects(self):
        self.assert_request_failure(TooManyRedirects())

    def test_regression_cab_3271_invalid_url(self):
        self.assert_request_failure(InvalidURL())

    def test_regression_cab_3271_run_counts_chunked_encoding_errors(self):
        with (
            patch.multiple(heartbeat, DURATION=2, RATE=1),
            patch.object(heartbeat, "time") as clock,
            patch.object(heartbeat.random, "uniform", return_value=1),
            patch.object(heartbeat.requests, "request", side_effect=ChunkedEncodingError),
            self.assertLogs(heartbeat.log, level="INFO") as logs,
        ):
            clock.monotonic.side_effect = lambda: clock.sleep.call_count
            exit_code = heartbeat.run()

        self.assertEqual(exit_code, 1)
        events = (json.loads(record.msg) for record in logs.records if record.msg.startswith("{"))
        summary = next(event for event in events if event.get("event") == "summary")
        self.assertEqual(summary["total_requests"], 2)
        self.assertEqual(summary["errors"], 2)
        self.assertEqual(summary["error_rate_pct"], 100.0)


if __name__ == "__main__":
    unittest.main()
