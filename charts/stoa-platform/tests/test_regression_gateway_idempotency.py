# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Offline Helm rendering of the gateway idempotency store."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

import yaml

CHART = pathlib.Path(__file__).resolve().parents[1]


def render(replicas=2, autoscaling=False, *, chart=CHART, **settings):
    values = {"stoaGateway": {"replicas": replicas, "idempotency": settings},
              "autoscaling": None if autoscaling is None else {"enabled": autoscaling}}
    if not settings:
        del values["stoaGateway"]["idempotency"]
    with tempfile.TemporaryDirectory() as directory:
        path = pathlib.Path(directory) / "overrides.yaml"
        path.write_text(yaml.safe_dump(values))
        return subprocess.run(
            ["helm", "template", "idem", str(chart), "-f", str(path),
             "-s", "templates/stoa-gateway-deployment.yaml"],
            text=True, capture_output=True,
        )


class GatewayIdempotencyTests(unittest.TestCase):
    def test_regression_reuse_legacy_values(self):
        # --reuse-values uses the previous chart's defaults in place of the new ones.
        with tempfile.TemporaryDirectory() as directory:
            chart = pathlib.Path(directory) / "chart"
            shutil.copytree(CHART, chart)
            path = chart / "values.yaml"
            values = yaml.safe_load(path.read_text())
            del values["stoaGateway"]["idempotency"]
            path.write_text(yaml.safe_dump(values))
            legacy = render(chart=chart)
            self.assertEqual(legacy.returncode, 0, legacy.stderr)
            self.assertEqual(legacy.stdout, render().stdout)

    def test_regression_integer_retention_from_values_file(self):
        for seconds in (600, 2592000):
            result = render(replicas=1, store="memory", retentionSecs=seconds)
            self.assertEqual(result.returncode, 0, result.stderr)
            pod = yaml.safe_load(result.stdout)["spec"]["template"]["spec"]
            env = pod["containers"][0]["env"]
            value, = [e["value"] for e in env if e["name"] == "STOA_IDEMPOTENCY_RETENTION_SECS"]
            self.assertEqual(value, str(seconds))
        for seconds in (1, 599, 600.5, 2592001, "600", True):
            with self.subTest(seconds=seconds):
                result = render(replicas=1, store="memory", retentionSecs=seconds)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("retentionSecs", result.stderr)

    def test_regression_explicit_store(self):
        default = render()
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertNotIn("IDEMPOTENCY", default.stdout)
        self.assertNotIn("idempotency-ca", default.stdout)
        self.assertIn("STOA_IDEMPOTENCY_STORE", render(replicas=1, store="memory").stdout)
        for settings in (dict(store="memory"), dict(store="memory", replicas=1, autoscaling=True),
                         dict(store="postgres"), dict(store="postgres", databaseUrlSecretRef={"name": "db"}),
                         dict(store="invalid"), dict(store="memory", replicas=1, retentionSecs=0)):
            with self.subTest(settings=settings):
                self.assertNotEqual(render(**settings).returncode, 0)

    def test_regression_postgres_secret_refs(self):
        ref = {"name": "database", "key": "url"}
        for ca in ({}, {"name": "roots", "key": "bundle"}):
            result = render(store="postgres", databaseUrlSecretRef=ref, caSecretRef=ca, retentionSecs=600)
            self.assertEqual(result.returncode, 0, result.stderr)
            pod = yaml.safe_load(result.stdout)["spec"]["template"]["spec"]
            container = pod["containers"][0]
            env = {entry["name"]: entry for entry in container["env"]}
            self.assertEqual(env["STOA_IDEMPOTENCY_DATABASE_URL"]["valueFrom"]["secretKeyRef"], ref)
            self.assertEqual(env["STOA_IDEMPOTENCY_RETENTION_SECS"]["value"], "600")
            if ca:
                mount, = [v for v in container["volumeMounts"] if v["name"] == "idempotency-ca"]
                self.assertTrue(mount["readOnly"])
                volume, = [v for v in pod["volumes"] if v["name"] == mount["name"]]
                self.assertEqual(volume["secret"]["secretName"], "roots")
                item, = volume["secret"]["items"]
                self.assertEqual(item["key"], "bundle")
                self.assertEqual(env["STOA_IDEMPOTENCY_CA_FILE"]["value"],
                                 mount["mountPath"] + "/" + item["path"])
            else:
                self.assertNotIn("STOA_IDEMPOTENCY_CA_FILE", env)

    def test_regression_null_values_and_misplaced_secrets(self):
        for store in ("", "memory"):
            for name in ("databaseUrlSecretRef", "caSecretRef"):
                result = render(replicas=1, store=store, **{name: {"name": "db", "key": "url"}})
                self.assertIn("Secret references require postgres", result.stderr)
        result = render(replicas=1, autoscaling=None, store="memory")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = render(store="postgres", databaseUrlSecretRef=None)
        self.assertIn("databaseUrlSecretRef.name is required", result.stderr)
