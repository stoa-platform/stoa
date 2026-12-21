#!/usr/bin/env python3
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Exercise JSON-RPC framing over real subprocess pipes."""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import onboarding_smoke  # noqa: E402
import relay_smoke  # noqa: E402


# regression for CAB-3265
class JsonRpcBufferingTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.shim = self.home / "fake_stoactl.py"
        messages = (
            b'{"jsonrpc":"2.0","method":"notifications/tools/list_changed"}\n'
            b'{"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n'
        )
        self.shim.write_text(
            f"#!{sys.executable}\n"
            "import os, sys, time\n"
            "sys.stdin.buffer.readline()\n"
            f"os.write(1, {messages!r})\n"
            "time.sleep(5)\n",
            encoding="utf-8",
        )
        self.shim.chmod(0o700)

    def _assert_response(
        self, client: relay_smoke.McpStdioClient | onboarding_smoke.McpStdioClient
    ) -> None:
        with client:
            assert client._proc is not None
            try:
                start = time.monotonic()
                response = client.request("ping", {})
                self.assertLess(time.monotonic() - start, 1.0)
                self.assertEqual(response["result"], {"ok": True})
            finally:
                # Stop the sleeping shim before close() waits for it.
                client._proc.terminate()

    def test_regression_cab_3265_relay(self) -> None:
        self._assert_response(
            relay_smoke.McpStdioClient(str(self.shim), "fake.sock", self.home, "relay", timeout=1.0)
        )

    def test_regression_cab_3265_onboarding(self) -> None:
        self._assert_response(
            onboarding_smoke.McpStdioClient(str(self.shim), "fake.sock", "onboarding", timeout=1.0)
        )


if __name__ == "__main__":
    unittest.main()
