# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

# regression for CAB-3266

from pathlib import Path

import pytest
import yaml

MANIFEST = Path(__file__).resolve().parents[1] / "gateway-healthcheck-cronjob.yaml"


@pytest.fixture
def healthcheck():
    with MANIFEST.open(encoding="utf-8") as stream:
        documents = [doc for doc in yaml.safe_load_all(stream) if doc]

    cronjob = next(
        doc
        for doc in documents
        if doc["kind"] == "CronJob" and doc["metadata"]["name"] == "gateway-healthcheck"
    )
    pod = cronjob["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    namespace = cronjob["metadata"]["namespace"]
    resources = {
        (doc["kind"], doc["metadata"]["name"]): doc
        for doc in documents
        if doc["metadata"].get("namespace") == namespace
    }
    return pod, resources


def test_regression_cab_3266_waits_for_rollout(healthcheck):
    pod, _ = healthcheck
    container = next(c for c in pod["containers"] if c["name"] == "healthcheck")
    script = container["command"][-1]
    assert any(line.strip().startswith("kubectl rollout status ") for line in script.splitlines())


def test_regression_cab_3266_bound_role_permissions(healthcheck):
    pod, resources = healthcheck
    account = resources["ServiceAccount", pod["serviceAccountName"]]["metadata"]
    bindings = [
        doc
        for (kind, _), doc in resources.items()
        if kind == "RoleBinding"
        and any(
            subject["kind"] == "ServiceAccount"
            and subject["name"] == account["name"]
            and subject["namespace"] == account["namespace"]
            for subject in doc["subjects"]
        )
    ]
    assert len(bindings) == 1
    ref = bindings[0]["roleRef"]
    assert ref["kind"] == "Role"
    role = resources["Role", ref["name"]]

    forbidden = {"delete", "*", "create", "update", "deletecollection"}
    deployment_verbs = set()
    for rule in role["rules"]:
        assert not forbidden.intersection(rule["verbs"]), rule
        if "apps" in rule["apiGroups"] and "deployments" in rule["resources"]:
            deployment_verbs.update(rule["verbs"])

    assert {"get", "list", "watch", "patch"} <= deployment_verbs
