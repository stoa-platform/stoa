"""Offline tests for the rendered gateway OpenAPI sync scripts."""
import pathlib
import re
import shutil
import subprocess
import unittest

import yaml

CHART = pathlib.Path(__file__).resolve().parents[1]
APIS = (
    '[{"id":"a","apiName":"Control-Plane-API","apiVersion":"1.0"},'
    '{"id":"b","apiName":"Control-Plane-API","apiVersion":"2.0"}]'
)


# regression for CAB-3270
@unittest.skipUnless(shutil.which("helm"), "helm is required to render the chart")
class GatewaySyncJobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rendered = subprocess.check_output([
            "helm", "template", "sync", str(CHART), "--set", "gatewaySync.enabled=true",
            "--show-only", "templates/gateway-openapi-sync-job.yaml",
        ], text=True)
        cls.specs = {
            (doc["kind"], doc["metadata"]["name"]): doc["spec"]
            for doc in yaml.safe_load_all(rendered) if doc
        }

    def assert_selects_version(self, job_spec):
        script = job_spec["template"]["spec"]["containers"][0]["command"][-1]
        # Join shell continuations and run only the pipeline after curl.
        match = re.search(r'API_ID=\$\(curl [^|\n]+\|\s*(grep .+)\)', script.replace("\\\n", ""))
        self.assertIsNotNone(match, "Missing API_ID lookup pipeline")
        result = subprocess.run(
            ["bash", "-c", match.group(1)],
            env={"API_NAME": "Control-Plane-API", "API_VERSION": "2.0"},
            input=APIS, text=True, capture_output=True, check=True,
        )
        self.assertEqual(result.stdout.strip(), "b")

    def test_regression_cab_3270_cronjob_selects_requested_version(self):
        cron_spec = self.specs["CronJob", "gateway-openapi-sync"]
        self.assert_selects_version(cron_spec["jobTemplate"]["spec"])

    def test_regression_cab_3270_manual_job_selects_requested_version(self):
        self.assert_selects_version(self.specs["Job", "gateway-openapi-sync-manual"])
