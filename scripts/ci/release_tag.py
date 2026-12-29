#!/usr/bin/env python3
"""Sign a missing release tag, or verify that a remote release tag is signed.

release_tag.py sign TAG REVISION    create, verify and push a keyless signed tag
release_tag.py verify TAG REVISION  check the tag published on origin

Tags created by a workflow are signed by gitsign with the GitHub OIDC identity
of that workflow. Tags pushed by a maintainer carry a GPG or SSH signature,
which GitHub must report as verified. Existing tags are never moved.
"""

import json
import os
import re
import subprocess
import sys
import time

REPOSITORY = "stoa-platform/stoa"
ISSUER = "https://token.actions.githubusercontent.com"
COMPONENT_TAG = re.compile(r"(control-plane-api|control-plane-ui|portal|stoa-gateway|stoa-go)-v[0-9][\w.-]*", re.ASCII)
HELM_TAG = re.compile(r"helm-v[0-9][\w.+-]*", re.ASCII)
PLATFORM_TAG = re.compile(r"v[0-9][\w.-]*", re.ASCII)
# The token stays in the environment, out of the command line and Git config.
CREDENTIALS = '!f() { echo username=x-access-token; echo "password=$GH_TOKEN"; }; f'


def fail(message):
    raise SystemExit(f"::error::{message}")


def workflow_for(tag):
    """Return the only workflow allowed to sign this tag, or None for maintainers only."""
    if COMPONENT_TAG.fullmatch(tag):
        return "release-please.yml"
    if HELM_TAG.fullmatch(tag):
        return "helm-release.yml"
    if PLATFORM_TAG.fullmatch(tag):
        return None
    fail(f"Unsupported release tag {tag!r}")


def git(*args):
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE).stdout


def read_tag(tag, revision):
    ref = f"refs/tags/{tag}"
    if git("cat-file", "-t", ref).strip() != b"tag":
        fail(f"{tag} is a lightweight tag. Release tags must be annotated and signed (see RELEASING.md)")
    raw = git("cat-file", "tag", ref)
    headers = raw.split(b"\n\n", 1)[0].decode().splitlines()
    # The signed name also prevents an older signed object from being reused under a new ref.
    if headers[:3] != [f"object {revision}", "type commit", f"tag {tag}"]:
        fail(f"{tag} does not name itself and commit {revision}")
    return raw


def verify_keyless(tag):
    workflow = workflow_for(tag)
    if workflow is None:
        fail(f"{tag} must be signed by a maintainer, not by a workflow")
    identity = f"https://github.com/{REPOSITORY}/.github/workflows/{workflow}@refs/heads/main"
    return subprocess.run(["gitsign", "verify-tag", "--certificate-identity", identity,
                           "--certificate-oidc-issuer", ISSUER, tag]).returncode == 0


def verify(tag, revision):
    workflow_for(tag)
    ref = f"refs/tags/{tag}"
    git("fetch", "--no-tags", "--force", "origin", f"{ref}:{ref}")
    raw = read_tag(tag, revision)
    if b"\n-----BEGIN SIGNED MESSAGE-----\n" in raw:
        if not verify_keyless(tag):
            fail(f"{tag} has no valid signature from its release workflow")
    elif re.search(rb"\n-----BEGIN (PGP|SSH) SIGNATURE-----\n", raw):
        sha = git("rev-parse", ref).decode().strip()
        result = json.loads(subprocess.check_output(["gh", "api", f"repos/{REPOSITORY}/git/tags/{sha}"]))
        if result["sha"] != sha or result["verification"]["verified"] is not True:
            fail(f"GitHub does not verify the signature of {tag}: {result['verification']['reason']}")
    else:
        fail(f"{tag} is annotated but not signed (see RELEASING.md)")
    print(f"{tag}: signed tag verified at {revision}")


def sign(tag, revision):
    if workflow_for(tag) is None:
        fail(f"{tag} must be signed by a maintainer, not by a workflow")
    os.environ["GITSIGN_TOKEN_PROVIDER"] = "github-actions"
    git("-c", "gpg.format=x509", "-c", "gpg.x509.program=gitsign",
        "-c", "user.name=github-actions[bot]",
        "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "tag", "-s", "-m", tag, tag, revision)
    read_tag(tag, revision)
    # The transparency log entry can take a few seconds to become searchable.
    for delay in (0, 2, 5, 10):
        time.sleep(delay)
        if verify_keyless(tag):
            break
    else:
        fail(f"The new signature of {tag} cannot be verified. The tag was not pushed")
    git("-c", "credential.helper=", "-c", f"credential.helper={CREDENTIALS}",
        "push", "origin", f"refs/tags/{tag}")
    print(f"{tag}: signed tag pushed at {revision}")


def main(args):
    if len(args) != 3 or args[0] not in ("sign", "verify") or not re.fullmatch("[0-9a-f]{40}", args[2]):
        raise SystemExit(__doc__)
    {"sign": sign, "verify": verify}[args[0]](args[1], args[2])


if __name__ == "__main__":
    main(sys.argv[1:])
