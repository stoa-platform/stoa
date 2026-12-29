# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Check the demo overlay against the audited release candidate without Docker."""

from hashlib import sha256
from pathlib import Path

import pytest
import yaml
from demo_candidate_images import REPOS, manifest

OVERLAY = Path(__file__).resolve().parents[3] / "deploy/docker-compose/docker-compose.demo.yml"

# release-candidate.txt (artifact 17392634840), META.text_sha in the release gate:
# https://github.com/stoa-platform/stoa/actions/runs/50691227675/job/156425652136
REVISION = "ff0f03a9dee7ad8a050b64d55c1e49a4f94260bf"
CANDIDATE_TEXT_SHA = "c0e8ca8336f91f373b9f6f3a033857f023793b794abfa7dcf327321d797e34ba"
BACKEND_INDEX_SHA256 = "07f4738e8f8920fe703407dd984edef052beab9b2bc715b43c83a0a91852b202"
INDEXES = {
    "stoa-gateway": "6f211f2294b2c0676a16a50d35d38200c1a15ff85678b02a0994f39916c48350",
    "control-plane-api": BACKEND_INDEX_SHA256,
    "control-plane-ui": "9d58bd79155bd5570a5ed4cd58b794aba438eb6400a049d58ecefa6c7347c2bb",
    "portal": "929416951938513068dad7375b07753a758b8b2f5dc2b4d0e80cfe8ee1da5979",
}
IMAGES = {
    repo: f"ghcr.io/stoa-platform/{repo}:sha-{REVISION[:7]}@sha256:{digest}"
    for repo, digest in INDEXES.items()
}
# The demo pins a newer gateway than this release candidate.
IMAGES["stoa-gateway"] = (
    "ghcr.io/stoa-platform/stoa-gateway:sha-51d5bef@sha256:"
    "9c2beacceb299fe7f09a7cee55a474f09f53480df6d108e1d8f3c57f22b8f611"
)
# SHA-256 of the image block that demo_candidate_images.py prints for the rendered demo.
DEMO_IMAGES_SHA = "b83472b00123bd46eea9cf449bf80c97937ab22c2b6925f23dde408e3c22d6ba"
PORTAL = {
    "VITE_TEST_GATEWAY_URL": "http://localhost:${PORT_GATEWAY:-8081}",
    "VITE_PORTAL_MODE": "non-production",
}


class ComposeLoader(yaml.SafeLoader):
    """Support the reset and sequence override tags used by the demo overlay."""


ComposeLoader.add_constructor("!reset", lambda loader, node: None)
ComposeLoader.add_constructor("!override", ComposeLoader.construct_sequence)


@pytest.fixture
def services():
    return yaml.load(OVERLAY.read_text(encoding="utf-8"), Loader=ComposeLoader)["services"]


def check_packaging(services):
    assert len(REPOS) == 9
    for name, repo in {**REPOS, "stoa-seeder": "control-plane-api"}.items():
        image = services.get(name, {}).get("image")
        assert image == IMAGES[repo], f"{name}.image"

    for key, expected in PORTAL.items():
        value = services["portal"].get("environment", {}).get(key)
        assert value == expected, f"portal.{key}"

    for name in ("db-migrate", "control-plane-api"):
        profile = services[name].get("environment", {}).get("STOA_DB_SEED_PROFILE")
        assert profile == "full", f"{name}.STOA_DB_SEED_PROFILE"


def test_regression_cab_3280_demo_packaging(services):
    check_packaging(services)


def test_demo_images_match_release_candidate_text(services):
    # Fingerprint the digests of all nine product services from the overlay alone,
    # so changing both the pins and IMAGES still fails.
    model = {"services": {name: services[name] for name in REPOS}}
    block = manifest(model, {}) + "\n"
    assert sha256(block.encode()).hexdigest() == DEMO_IMAGES_SHA

    # Reproduce candidate-manifest offline with the gateway of the release candidate:
    # the other images must still match the original nine-service release artifact.
    refs = {repo: services[repo]["image"].replace(f":sha-{REVISION[:7]}@", "@") for repo in INDEXES}
    refs["stoa-gateway"] = f"ghcr.io/stoa-platform/stoa-gateway@sha256:{INDEXES['stoa-gateway']}"
    candidate = (
        f"revision {REVISION}\n"
        "tag control-plane-ui-v1.16.0\n"
        "tag stoa-gateway-v0.9.64\n"
        f"{manifest(model, refs)}\n"
    )
    assert sha256(candidate.encode()).hexdigest() == CANDIDATE_TEXT_SHA


@pytest.mark.parametrize(
    ("service", "key", "value"),
    [
        (
            "portal",
            "image",
            "ghcr.io/stoa-platform/portal:sha-ff0f03a@sha256:"
            "4900deb20db7d2a2de8cc9db5844918ffe5e978fc215c28bab8b41d0b4e94ca0",
        ),
        ("stoa-gateway-staging", "image", IMAGES["stoa-gateway"].replace("sha-51d5bef", "other")),
        ("portal", "VITE_TEST_GATEWAY_URL", None),
        ("portal", "VITE_TEST_GATEWAY_URL", "http://localhost:8081"),
        ("portal", "VITE_PORTAL_MODE", None),
        ("portal", "VITE_PORTAL_MODE", "production"),
        ("db-migrate", "STOA_DB_SEED_PROFILE", "none"),
        ("control-plane-api", "STOA_DB_SEED_PROFILE", "none"),
        ("db-migrate", "STOA_DB_SEED_PROFILE", "${STOA_DB_SEED_PROFILE:-full}"),
        ("control-plane-api", "STOA_DB_SEED_PROFILE", "${STOA_DB_SEED_PROFILE:-full}"),
    ],
)
def test_rejects_packaging_drift(services, service, key, value):
    target = services[service] if key == "image" else services[service]["environment"]
    if value is None:
        del target[key]
    else:
        target[key] = value

    with pytest.raises(AssertionError, match=rf"^{service}\.{key}"):
        check_packaging(services)
