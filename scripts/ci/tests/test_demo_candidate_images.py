# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for the staging gateway and reusable smoke contract."""

import json
import sys
import unittest
from pathlib import Path

import yaml

CI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CI))
from demo_candidate_images import PREFIX, REPOS, manifest  # noqa: E402

SMOKE = yaml.safe_load((CI.parents[1] / ".github/workflows/demo-smoke.yml").read_text())
STAGING = "stoa-gateway-staging"


class CandidateImages(unittest.TestCase):
    def setUp(self):
        self.services = {
            k: {"image": PREFIX + v + ":demo@sha256:" + "a" * 64} for k, v in REPOS.items()
        }
        self.model = {"services": self.services}

    def test_contract(self):
        steps = SMOKE["jobs"]["demo-smoke"]["steps"]
        maps = [
            json.loads(s["env"]["PRODUCT_REPOS"])
            for s in steps
            if "PRODUCT_REPOS" in s.get("env", {})
        ]
        self.assertEqual(maps, [REPOS, REPOS])
        self.assertEqual(len(REPOS), 9)
        self.assertEqual(manifest(self.model, {}).count(" pinned "), 9)
        ref = PREFIX + "stoa-gateway@sha256:" + "b" * 64
        lines = manifest(self.model, {"stoa-gateway": ref}).splitlines()
        self.assertEqual(len(lines), 9)
        self.assertIn(f"image {STAGING} built {ref}", lines)
        self.assertEqual(sum(line.endswith(" built " + ref) for line in lines), 4)

    def test_drift(self):
        with self.assertRaises(ValueError):
            manifest(self.model, {"stoa-gateway": "latest"})
        self.services[STAGING]["image"] = PREFIX + "stoa-gateway@sha256:" + "c" * 64
        with self.assertRaises(ValueError):
            manifest(self.model, {})
        del self.services[STAGING]
        with self.assertRaises(ValueError):
            manifest(self.model, {})

    def test_concurrency(self):
        group = SMOKE["concurrency"]["group"]
        self.assertIn(
            "inputs.images != '' && format('candidate-{0}-{1}', github.run_id, github.run_attempt)",
            group,
        )
        self.assertIn("|| github.event.pull_request.number || github.ref", group)
        self.assertIn(
            "inputs.images == '' && github.event_name == 'pull_request'",
            SMOKE["concurrency"]["cancel-in-progress"],
        )
