# regression for CAB-3233
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BENCHMARK_DIR = Path(__file__).resolve().parent
if str(BENCHMARK_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARK_DIR))

import server  # noqa: E402


class GatewaySizeFullCatalogRegressionTest(unittest.TestCase):
    def test_regression_cab_3233_gateway_size_full_catalog(self):
        full_size = len(server.TOOLS)
        script = BENCHMARK_DIR / "runner.py"
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            command = [
                sys.executable,
                str(script),
                "--output-dir",
                str(output_dir),
                "--gateway-size",
                str(full_size),
            ]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, msg=result.stderr)

            data = json.loads((output_dir / "results.json").read_text(encoding="utf-8"))
            gateway_rows = [
                row for row in data["rows"] if row.get("mode") == "gateway" or "mode" not in row
            ]
            self.assertTrue(gateway_rows)
            self.assertTrue(all(row["tool_count"] == full_size for row in gateway_rows))


if __name__ == "__main__":
    unittest.main()
