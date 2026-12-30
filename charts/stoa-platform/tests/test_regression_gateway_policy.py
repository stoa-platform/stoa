# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""The mounted policy replaces the one built into the gateway, so both must be the same file."""
import pathlib
import subprocess
import unittest

import yaml

CHART = pathlib.Path(__file__).resolve().parents[1]
ROOT = CHART.parents[1]
SOURCE = ROOT / "stoa-gateway/policies/default.rego"
COPY = CHART / "policies/default.rego"


def render(values):
    result = subprocess.run(
        ["helm", "template", "gateway-policy", str(CHART), "-f", str(values)],
        text=True, capture_output=True, check=True,
    )
    documents = filter(None, yaml.safe_load_all(result.stdout))
    return {(doc["kind"], doc["metadata"]["name"]): doc for doc in documents}


class GatewayPolicyTests(unittest.TestCase):
    def test_regression_chart_copy_is_the_gateway_policy(self):
        self.assertTrue(
            COPY.read_bytes() == SOURCE.read_bytes(),
            "The chart policy differs from the gateway policy. Run: "
            f"cp {SOURCE.relative_to(ROOT)} {COPY.relative_to(ROOT)}",
        )

    def test_regression_gateway_loads_its_current_policy_with_each_values_file(self):
        for values in sorted(CHART.glob("values*.yaml")):
            with self.subTest(values=values.name):
                objects = render(values)
                pod = objects["Deployment", "stoa-gateway"]["spec"]["template"]["spec"]
                container = pod["containers"][0]
                env = {v["name"]: v.get("value") for v in container["env"]}
                path = pathlib.PurePosixPath(env["STOA_POLICY_PATH"])
                mount, = [m for m in container["volumeMounts"] if m["mountPath"] == str(path.parent)]
                volume, = [v for v in pod["volumes"] if v["name"] == mount["name"]]
                policies = objects["ConfigMap", volume["configMap"]["name"]]["data"]
                # The template strips the final newline.
                self.assertTrue(
                    policies[path.name] == SOURCE.read_text(encoding="utf-8").rstrip("\n"),
                    "The rendered policy is not the gateway policy",
                )

    def test_regression_gateway_can_read_guardrail_policies(self):
        crd = yaml.safe_load((CHART / "crds/guardrailpolicies.gostoa.dev.yaml").read_text(encoding="utf-8"))
        group, plural = crd["spec"]["group"], crd["spec"]["names"]["plural"]
        for values in sorted(CHART.glob("values*.yaml")):
            with self.subTest(values=values.name):
                enabled = yaml.safe_load(values.read_text(encoding="utf-8"))["stoaGateway"]["k8s"]["enabled"]
                objects = render(values)
                role = objects.get(("ClusterRole", "stoa-gateway-crd-watcher"))
                self.assertEqual(role is not None, enabled)
                if not enabled:
                    continue
                granted = [r["verbs"] for r in role["rules"]
                           if group in r["apiGroups"] and plural in r["resources"]]
                self.assertEqual(granted, [["list", "watch"]])
                # The watcher reads all namespaces, so the binding must be cluster-wide.
                binding = objects["ClusterRoleBinding", "stoa-gateway-crd-watcher"]
                self.assertEqual(binding["roleRef"]["name"], role["metadata"]["name"])
                pod = objects["Deployment", "stoa-gateway"]["spec"]["template"]["spec"]
                self.assertEqual([s["name"] for s in binding["subjects"]], [pod["serviceAccountName"]])


if __name__ == "__main__":
    unittest.main()
