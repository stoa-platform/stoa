"""Verify the gateway auto-registration setting in the rendered Deployment."""
import pathlib
import subprocess
import unittest

import yaml

CHART = pathlib.Path(__file__).resolve().parents[1]


def auto_register_value(values):
    result = subprocess.run(
        ["helm", "template", "autoregister", str(CHART), "-f", "-"],
        input=yaml.safe_dump({"stoaGateway": values}),
        text=True,
        capture_output=True,
        check=True,
    )
    deployment = next(
        doc for doc in yaml.safe_load_all(result.stdout)
        if doc and doc.get("kind") == "Deployment"
        and doc["metadata"]["name"] == "stoa-gateway"
    )
    variables = deployment["spec"]["template"]["spec"]["containers"][0]["env"]
    return next(v["value"] for v in variables if v["name"] == "STOA_AUTO_REGISTER")


# regression for CAB-3268
class GatewayAutoRegisterTests(unittest.TestCase):
    def test_regression_cab_3268_false_is_preserved(self):
        self.assertEqual(auto_register_value({"autoRegister": False}), "false")

    def test_regression_cab_3268_true(self):
        self.assertEqual(auto_register_value({"autoRegister": True}), "true")

    def test_regression_cab_3268_default(self):
        self.assertEqual(auto_register_value({}), "true")


if __name__ == "__main__":
    unittest.main()
