# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""What the public address of the API passes on when a client asks for an internal route."""

from pathlib import Path

import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

HTTP_ROUTES = Path(__file__).resolve().parents[2] / "k8s" / "gateway-api" / "httproutes" / "stoa-system.yaml"


def _path_passed_to_the_api(path: str) -> str:
    """Apply the rules of api.gostoa.dev to a path. The longest matching prefix wins."""
    rules = {}
    for route in yaml.safe_load_all(HTTP_ROUTES.read_text()):
        if "api.gostoa.dev" in route["spec"]["hostnames"]:
            for rule in route["spec"]["rules"]:
                for match in rule.get("matches", [{"path": {"value": "/"}}]):
                    rules[match["path"]["value"].rstrip("/")] = rule
    rule = rules[max((prefix for prefix in rules if f"{path}/".startswith(f"{prefix}/")), key=len)]
    for entry in rule.get("filters", []):
        if entry["type"] == "URLRewrite":
            return entry["urlRewrite"]["path"]["replaceFullPath"]
    return path


def _api_paths(app: FastAPI, prefix: str) -> list[str]:
    paths = [route.path for route in app.routes if route.path.startswith(prefix)]
    assert paths
    return paths


def test_regression_public_address_does_not_serve_the_internal_routes(app) -> None:
    client = TestClient(app)
    for path in _api_paths(app, "/internal/"):
        assert client.get(_path_passed_to_the_api(path)).status_code == 404, path


def test_regression_public_address_still_serves_gateways_outside_the_cluster(app) -> None:
    for path in _api_paths(app, "/v1/internal/"):
        assert _path_passed_to_the_api(path) == path
