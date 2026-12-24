# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""The gateway audit queue needs a writable folder: its root filesystem is read-only."""
import pathlib
import subprocess
import unittest

import yaml

CHART = pathlib.Path(__file__).resolve().parents[1]
NAME = "stoa-gateway"


def render(audit_spool):
    values = {"stoaGateway": {"auditSpool": audit_spool}, "autoscaling": {"enabled": True}}
    result = subprocess.run(
        ["helm", "template", "audit-spool", str(CHART), "-f", "-"],
        input=yaml.safe_dump(values), text=True, capture_output=True, check=True,
    )
    documents = filter(None, yaml.safe_load_all(result.stdout))
    return {(doc["kind"], doc["metadata"]["name"]): doc for doc in documents}


class GatewayAuditSpoolTests(unittest.TestCase):
    def queue_volume(self, workload):
        """Name of the volume mounted at the configured queue folder."""
        container = workload["spec"]["template"]["spec"]["containers"][0]
        self.assertTrue(container["securityContext"]["readOnlyRootFilesystem"])
        env = {v["name"]: v.get("value") for v in container["env"]}
        folder = pathlib.PurePosixPath(env["STOA_AUDIT_SPOOL_DIR"])
        mount, = [m for m in container["volumeMounts"] if folder.is_relative_to(m["mountPath"])]
        self.assertFalse(mount.get("readOnly", False))
        return mount["name"]

    def test_regression_queue_folder_is_writable_by_default(self):
        objects = render({})
        workload = objects["Deployment", NAME]
        volumes = {v["name"]: v for v in workload["spec"]["template"]["spec"]["volumes"]}
        volume = volumes[self.queue_volume(workload)]
        self.assertEqual(volume["emptyDir"], {"sizeLimit": "128Mi"})
        self.assertEqual(objects["HorizontalPodAutoscaler", NAME]["spec"]["scaleTargetRef"]["kind"],
                         "Deployment")

    def test_regression_each_pod_can_keep_its_queue_on_a_persistent_volume(self):
        objects = render({"size": "1Gi",
                          "persistence": {"enabled": True, "storageClassName": "fast"}})
        self.assertNotIn(("Deployment", NAME), objects)
        workload = objects["StatefulSet", NAME]
        self.assertNotIn("strategy", workload["spec"])
        self.assertIn(("Service", workload["spec"]["serviceName"]), objects)
        claim, = workload["spec"]["volumeClaimTemplates"]
        self.assertEqual(claim["metadata"]["name"], self.queue_volume(workload))
        self.assertEqual(claim["spec"], {
            "accessModes": ["ReadWriteOnce"], "storageClassName": "fast",
            "resources": {"requests": {"storage": "1Gi"}},
        })
        volumes = workload["spec"]["template"]["spec"]["volumes"]
        self.assertNotIn(claim["metadata"]["name"], [v["name"] for v in volumes])
        self.assertEqual(objects["HorizontalPodAutoscaler", NAME]["spec"]["scaleTargetRef"]["kind"],
                         "StatefulSet")


if __name__ == "__main__":
    unittest.main()
