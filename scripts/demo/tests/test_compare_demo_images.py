# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Offline CLI checks using only synthetic product projections."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "compare_demo_images.py"
API_ROW = {
    "service": "api",
    "image": "sentinel.invalid:5000/demo/api@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
}
GATEWAY_ROW = {
    "service": "gateway",
    "image": "sentinel.invalid:5000/demo/gateway@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
}
API = API_ROW["image"]
REPO, _, DIGEST = API.partition("@")
PIN = "@" + DIGEST


def projection(*pairs, architecture="amd64"):
    return {
        "revision": "sentinel-revision",
        "architecture": architecture,
        "services": list(pairs),
    }


MODEL = projection(API_ROW)


def run_cli(tmp_path, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=5,
    )


def check(tmp_path, model, observed, status, verdicts):
    for name, data in [("model.json", model), ("observations.json", observed)]:
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        (tmp_path / name).write_bytes(raw)
    result = run_cli(tmp_path, "model.json", "observations.json")
    assert result.returncode == status
    assert result.stdout == verdicts
    assert result.stderr == ""


@pytest.mark.parametrize("architecture", ["amd64", "arm64"])
def test_shared_images_completed_init_and_new_gateway(tmp_path, architecture):
    rows = [
        GATEWAY_ROW,
        dict(GATEWAY_ROW, service="gateway-staging"),
        dict(API_ROW, service="db-migrate"),
        API_ROW,
    ]
    model = projection(*rows, architecture=architecture)
    rows[-1] = dict(API_ROW, image=REPO + ":candidate-1.0" + PIN)
    observed = projection(*reversed(rows), architecture=architecture)
    verdicts = "api MATCH\ndb-migrate MATCH\ngateway MATCH\ngateway-staging MATCH\n"
    check(tmp_path, model, observed, 0, verdicts)
    check(tmp_path, observed, model, 0, verdicts)


def test_regression_cab_3028_swapped_images_preserve_digest_set(tmp_path):
    model = projection(API_ROW, GATEWAY_ROW)
    swapped = projection(dict(API_ROW, service="gateway"), dict(GATEWAY_ROW, service="api"))
    check(tmp_path, model, swapped, 1, "api MISMATCH\ngateway MISMATCH\n")


def test_missing_and_extra_init(tmp_path):
    with_init = projection(API_ROW, dict(API_ROW, service="db-migrate"))
    check(tmp_path, with_init, MODEL, 1, "api MATCH\ndb-migrate MISSING\n")
    check(tmp_path, MODEL, with_init, 1, "api MATCH\ndb-migrate EXTRA\n")


def test_changed_digest(tmp_path):
    changed = projection(dict(API_ROW, image=API[:-1] + "c"))
    check(tmp_path, MODEL, changed, 1, "api MISMATCH\n")


@pytest.mark.parametrize("image", [REPO + "-other" + PIN, API.replace("5000", "5001")])
def test_changed_repository_or_port(tmp_path, image):
    check(tmp_path, MODEL, projection(dict(API_ROW, image=image)), 1, "api MISMATCH\n")


@pytest.mark.parametrize("changes", [{"revision": "sentinel-other"}, {"architecture": "arm64"}])
def test_drift(tmp_path, changes):
    check(tmp_path, MODEL, {**MODEL, **changes}, 1, "MISMATCH\n")


@pytest.mark.parametrize(
    "image",
    [
        None,
        "api:latest",
        PIN,
        "https://" + API,
        "bad//path" + PIN,
        "registry:bad/api" + PIN,
        "registry:65536/api" + PIN,
        REPO + ":tag:other" + PIN,
        REPO + ":" + PIN,
        API[:-1],
        API + "0",
        API[:-1] + "z",
        API.replace("sha256", "sha512"),
        API + "\n",
    ],
)
def test_invalid_image_even_when_identical(tmp_path, image):
    bad = projection(dict(API_ROW, image=image))
    check(tmp_path, bad, bad, 2, "INVALID\n")


@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b'{"sentinel":',
        b"sentinel\xff",
        b'{"revision":"sentinel",' + json.dumps(MODEL).encode()[1:],
        json.dumps(MODEL).replace('"service":', '"service":"sentinel","service":').encode(),
        [{"Config": {"Env": ["sentinel"]}}],
        {**MODEL, "environment": "sentinel"},
        {**MODEL, "revision": ""},
        {**MODEL, "revision": 42},
        {**MODEL, "architecture": " "},
        {**MODEL, "services": {"api": API}},
        projection(),
        projection(None),
        projection({"service": "api"}),
        projection({**API_ROW, "Config": "sentinel"}),
        projection(dict(API_ROW, service="api\nsentinel")),
        projection(dict(API_ROW, service="")),
        projection(dict(GATEWAY_ROW, service="api"), API_ROW),
    ],
)
def test_invalid_projection_on_either_side(tmp_path, bad):
    check(tmp_path, MODEL, bad, 2, "INVALID\n")
    check(tmp_path, bad, MODEL, 2, "INVALID\n")


@pytest.mark.parametrize("args", [["sentinel"], ["sentinel", "missing.json"]])
def test_invalid_arguments_and_unreadable_files_do_not_echo_paths(tmp_path, args):
    result = run_cli(tmp_path, *args)
    assert (result.returncode, result.stdout, result.stderr) == (2, "INVALID\n", "")
