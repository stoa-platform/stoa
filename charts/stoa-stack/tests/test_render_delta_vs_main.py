"""Helm render compared with a pinned main baseline.

Baseline is origin/main 9199b3442fb8ffdb387c5cfc0934e88e867afe0f, rendered with
``helm template <chart> <chart> --namespace stoa-system`` and the values files
shipped in the repo. Helm 3.14 (CI) and 3.16 produce the same normalized text.

``stoa-internal-keys`` data is generated with ``randAlphaNum`` whenever
``lookup`` cannot see a cluster, so those three values are redacted before
hashing. They are not part of the delta.

Expected delta, and nothing else:

- ``stoa-platform`` + ``values-staging.yaml``: ServiceMonitor
  ``stoa-control-plane-api`` environment label ``dev`` -> ``staging``
- ``stoa-platform`` + ``values-prod.yaml``: the same label ``dev`` -> ``prod``
- ``stoa-platform`` in all four scenarios: CAB-2628 changes the
  ``stoa-gateway`` Deployment liveness path from ``/health`` to ``/health/live``.
  The sidecar has the same change and is disabled in these scenarios.
- ``stoa-platform`` in all four scenarios: CAB-3270 makes the
  ``gateway-openapi-sync-manual`` hook Job filter the gateway API by
  ``apiVersion`` as well as ``apiName``, like the CronJob.
- ``stoa-platform`` in all four scenarios: the ``stoa-gateway`` Deployment gets an
  ``emptyDir`` for its audit queue and ``STOA_AUDIT_SPOOL_DIR`` set to that folder.
- ``stoa-platform`` in all four scenarios: ``default.rego`` in the
  ``stoa-gateway-policies`` ConfigMap is the current gateway policy, copied from
  ``stoa-gateway/policies/default.rego``. It includes the comment that maps the
  hints of federated MCP tools to actions. The policy rules do not change.
- ``stoa-observability`` default, ``values-dev.yaml`` and ``values-prod.yaml``:
  identical to main
- ``stoa-stack`` does not exist on main. Its default render equals
  ``-f values.yaml``, and the shared environment label is ``dev``.

Delta checked in the rendered text and removed before hashing, so the digests do
not include it:

- ``stoa-platform`` + ``values-dev.yaml``, ``values-staging.yaml`` and
  ``values-prod.yaml``: the ``stoa-gateway-crd-watcher`` ClusterRole lets the gateway
  list and watch ``guardrailpolicies``. The default values do not render this role.

Run: python3 -B -m unittest discover -s charts/stoa-stack/tests -p test_render_delta_vs_main.py -v
"""

import hashlib
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import yaml

CHARTS = Path(__file__).resolve().parents[2]
MAIN = "9199b3442fb8ffdb387c5cfc0934e88e867afe0f"
NAMESPACE = "stoa-system"
GENERATED_SECRET = re.compile(
    r"(?m)^(  (?:gateway-consumer-key|chat-internal-key|jwt-signing-key)): .+$"
)
CONTROL_PLANE_ENVIRONMENT = re.compile(
    r"(name: stoa-control-plane-api\n.*?targetLabel: environment\n          replacement: )(\S+)",
    re.S,
)

# SHA-256 of the normalized main render with the CAB-2628 liveness change,
# the CAB-3270 hook Job apiVersion filter, the audit queue volume and the
# current gateway policy.
# That policy includes the comment on the actions of federated MCP tools.
# Staging and prod still use main's "dev" control-plane label for hashing.
EXPECTED_SHA256 = {
    "stoa-platform--default": "3cd8ced62f5f80b3dbf3446ee51e47b90566bc0453e2a419f22ae11e0203536e",
    "stoa-platform--values-dev": "0edde894c16b5e7730db449cffd59b621577ac0d7213364d3d38111d1493f720",
    "stoa-platform--values-staging": "b439a700e5e2d8310da147d37920c8eab4f6910ad393d171bd7d90ee757c1fd4",
    "stoa-platform--values-prod": "2a11c83f0c984d85f4f5ae33bee2b029a8c341ce53b45148883894b95cb5fd82",
    "stoa-observability--default": "0e5f8e5a4ecba43f43404a219637e6d6f5ea394081de6a8f0ae045e534af9da7",
    "stoa-observability--values-dev": "a7518f140a9e6178c1cd626bbcfb2095a71d511c0e692d5f0630377bbf9192de",
    "stoa-observability--values-prod": "6044a25eac9f0c634f268fafe884ff9a271fb9e1c917b3fa058e25c59a756b1e",
}

# scenario -> (chart, values file or None, environment label on the combined render)
# None means this chart has no control-plane ServiceMonitor.
SCENARIOS = (
    ("stoa-platform--default", "stoa-platform", None, "dev"),
    ("stoa-platform--values-dev", "stoa-platform", "values-dev.yaml", "dev"),
    ("stoa-platform--values-staging", "stoa-platform", "values-staging.yaml", "staging"),
    ("stoa-platform--values-prod", "stoa-platform", "values-prod.yaml", "prod"),
    ("stoa-observability--default", "stoa-observability", None, None),
    ("stoa-observability--values-dev", "stoa-observability", "values-dev.yaml", None),
    ("stoa-observability--values-prod", "stoa-observability", "values-prod.yaml", None),
)

# Rule added to the stoa-gateway-crd-watcher ClusterRole, and the scenarios that render it.
GUARDRAIL_POLICY_RULE = """\
  # The watcher only lists and watches; policies are read in every tenant namespace.
  - apiGroups:
      - gostoa.dev
    resources:
      - guardrailpolicies
    verbs:
      - list
      - watch
"""
GUARDRAIL_POLICY_SCENARIOS = {
    "stoa-platform--values-dev",
    "stoa-platform--values-staging",
    "stoa-platform--values-prod",
}


def helm(*arguments):
    executable = shutil.which("helm")
    if not executable:
        raise RuntimeError("Helm is required to compare rendered charts with main.")
    return subprocess.run([executable, *arguments], capture_output=True, text=True, check=False)


def normalize(text):
    return GENERATED_SECRET.sub(r"\1: REDACTED_GENERATED", text)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def render(chart, values=None):
    command = ["template", chart, str(CHARTS / chart), "--namespace", NAMESPACE]
    if values is not None:
        command += ["-f", str(CHARTS / chart / values)]
    result = helm(*command)
    if result.returncode != 0:
        raise AssertionError(f"helm {' '.join(command)} failed:\n{result.stderr}")
    return result.stdout


def control_plane_label(text):
    return [match.group(2) for match in CONTROL_PLANE_ENVIRONMENT.finditer(text)]


class CombinedRenderDeltaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        built = helm("dependency", "build", str(CHARTS / "stoa-stack"))
        if built.returncode != 0:
            raise AssertionError(f"helm dependency build failed:\n{built.stderr}")

    def test_renders_match_main_with_documented_deltas(self):
        for scenario, chart, values, label in SCENARIOS:
            with self.subTest(scenario=scenario):
                rendered = normalize(render(chart, values))
                found = control_plane_label(rendered)
                if label is None:
                    self.assertEqual(found, [])
                    comparable = rendered
                else:
                    self.assertEqual(found, [label], found)
                    # Main keeps the chart default "dev" on this ServiceMonitor.
                    # Staging and prod overlays now follow global.environment.
                    comparable = CONTROL_PLANE_ENVIRONMENT.sub(r"\1dev", rendered, count=1)
                self.assertEqual(
                    comparable.count(GUARDRAIL_POLICY_RULE),
                    int(scenario in GUARDRAIL_POLICY_SCENARIOS),
                    f"{scenario}: unexpected number of guardrailpolicies rules",
                )
                comparable = comparable.replace(GUARDRAIL_POLICY_RULE, "")
                self.assertEqual(
                    digest(comparable),
                    EXPECTED_SHA256[scenario],
                    f"{scenario} no longer matches main {MAIN} with the documented deltas",
                )

    def test_umbrella_default_render_matches_its_values_file(self):
        default = normalize(render("stoa-stack"))
        explicit = normalize(render("stoa-stack", "values.yaml"))
        self.assertEqual(default, explicit)
        self.assertEqual(control_plane_label(default), ["dev"])
        documents = [doc for doc in yaml.safe_load_all(default) if doc]
        gateway, = [doc for doc in documents
                    if doc["kind"] == "Deployment" and doc["metadata"]["name"] == "stoa-gateway"]
        env = {item["name"]: item.get("value")
               for item in gateway["spec"]["template"]["spec"]["containers"][0]["env"]}
        self.assertEqual(env["STOA_ENVIRONMENT"], "dev")
        alloy, = [doc for doc in documents
                  if doc["kind"] == "ConfigMap" and doc["metadata"]["name"] == "stoa-alloy-config"]
        self.assertIn('environment = "dev"', alloy["data"]["config.alloy"])

    def test_helm_lint_accepts_default_and_environment_values(self):
        for scenario, chart, values, _label in SCENARIOS:
            with self.subTest(scenario=scenario):
                command = ["lint", str(CHARTS / chart)]
                if values is not None:
                    command += ["-f", str(CHARTS / chart / values)]
                result = helm(*command)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = helm("lint", str(CHARTS / "stoa-stack"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
