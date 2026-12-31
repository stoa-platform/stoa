#!/usr/bin/env python3
"""Sign a missing release tag, or verify that a remote release tag is signed.

release_tag.py sign TAG REVISION    create, verify and push a signed tag
release_tag.py verify TAG REVISION  check the tag published on origin

Release tags carry a GPG or SSH signature, which GitHub must report as verified.
The workflows sign with the key and tagger of the release-signing environment.
Maintainers sign with their own key. Existing tags are never moved.
"""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

REPOSITORY = "stoa-platform/stoa"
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


def verify(tag, revision):
    workflow_for(tag)
    ref = f"refs/tags/{tag}"
    git("fetch", "--no-tags", "--force", "origin", f"{ref}:{ref}")
    raw = read_tag(tag, revision)
    if not re.search(rb"\n-----BEGIN (PGP|SSH) SIGNATURE-----\n", raw):
        fail(f"{tag} is annotated but not signed with a GPG or SSH key (see RELEASING.md)")
    sha = git("rev-parse", ref).decode().strip()
    result = json.loads(subprocess.check_output(["gh", "api", f"repos/{REPOSITORY}/git/tags/{sha}"]))
    if result["sha"] != sha or result["verification"]["verified"] is not True:
        fail(f"GitHub does not verify the signature of {tag}: {result['verification']['reason']}")
    print(f"{tag}: signed tag verified at {revision}")


def signing_settings():
    """Take the signing settings out of the environment, so that no other process inherits the key."""
    names = ("RELEASE_SIGNING_KEY", "RELEASE_SIGNING_KEY_TYPE", "RELEASE_TAGGER_NAME", "RELEASE_TAGGER_EMAIL")
    values = [os.environ.pop(name, "") for name in names]
    for name, value in zip(names, values, strict=True):
        if not value.strip():
            fail(f"{name} is not set in the release-signing environment (see RELEASING.md)")
    key, kind, name, email = values
    if kind not in ("ssh", "gpg"):
        fail("RELEASE_SIGNING_KEY_TYPE must be ssh or gpg")
    if not name.isprintable() or name != name.strip() or set(name) & set("<>"):
        fail("RELEASE_TAGGER_NAME is not a valid Git name")
    if not re.fullmatch(r"[\w.%+\[\]-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", email, re.ASCII):
        fail("RELEASE_TAGGER_EMAIL is not a valid email address")
    # Secrets often lose the final newline, which OpenSSH requires.
    return key.replace("\r\n", "\n").strip() + "\n", kind, name, email


@contextmanager
def signer(key, kind, name, email):
    """Load the key in a private directory and yield a function that runs Git with it.

    HOME is that directory, so neither the user's keys nor their Git and GPG settings apply.
    """
    with tempfile.TemporaryDirectory(prefix="sign-", dir=os.environ.get("RUNNER_TEMP")) as home:
        env = {"PATH": os.environ["PATH"], "HOME": home, "TMPDIR": home, "GNUPGHOME": home,
               "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}

        def run(*command, **kwargs):
            # GPG can echo a malformed key in its errors, escaped, so GitHub would not mask it.
            return subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **kwargs)

        unusable = f"RELEASE_SIGNING_KEY is not a usable {kind} private key without a passphrase"
        try:
            if kind == "ssh":
                path, signers = Path(home, "key"), Path(home, "allowed_signers")
                path.touch(0o600)
                path.write_bytes(os.fsencode(key))
                # The empty passphrase makes an encrypted key fail instead of prompting.
                public = run("ssh-keygen", "-y", "-P", "", "-f", str(path), stdin=subprocess.DEVNULL)
                if public.returncode:
                    fail(unusable)
                public_key = " ".join(public.stdout.decode(errors="replace").split()[:2])
                Path(home, "key.pub").write_text(public_key + "\n")
                signers.write_text(f'{email} namespaces="git" {public_key}\n')
                options = ["gpg.format=ssh", "gpg.ssh.program=ssh-keygen", f"user.signingKey={path}",
                           f"gpg.ssh.allowedSignersFile={signers}"]
            else:
                Path(home, "gpg.conf").write_text("batch\nno-tty\npinentry-mode error\n")
                imported = run("gpg", "--quiet", "--import", input=os.fsencode(key))
                listed = run("gpg", "--with-colons", "--list-secret-keys").stdout.decode(errors="replace")
                records = [line.split(":") for line in listed.splitlines()]
                primary = [i for i, record in enumerate(records) if record[0] == "sec"]
                if imported.returncode or len(primary) != 1:
                    fail(unusable)
                fingerprint = next(r[9] for r in records[primary[0]:] if r[0] == "fpr")
                options = ["gpg.format=openpgp", "gpg.program=gpg", f"user.signingKey={fingerprint}"]
            options = [arg for option in options for arg in ("-c", option)]
            yield lambda *args: run("git", *options, *args, stdin=subprocess.DEVNULL).returncode == 0
        finally:
            if kind == "gpg":
                run("gpgconf", "--kill", "all")


def sign(tag, revision):
    workflow = workflow_for(tag)
    if workflow is None:
        fail(f"{tag} must be signed by a maintainer, not by a workflow")
    if os.environ.get("GITHUB_WORKFLOW_REF") != f"{REPOSITORY}/.github/workflows/{workflow}@refs/heads/main":
        fail(f"{tag} can only be signed by {workflow} on main")
    settings = signing_settings()
    with signer(*settings) as signed_git:
        if not signed_git("tag", "-s", "-m", tag, tag, revision):
            fail(f"{tag} cannot be signed with RELEASE_SIGNING_KEY. The tag was not pushed")
        # Git drops some characters from names, so compare with what it recorded.
        tagger = read_tag(tag, revision).split(b"\n")[3].decode().rsplit(" ", 2)[0]
        if tagger != "tagger {2} <{3}>".format(*settings):
            fail(f"{tag} does not record RELEASE_TAGGER_NAME and RELEASE_TAGGER_EMAIL. The tag was not pushed")
        if not signed_git("tag", "-v", tag):
            fail(f"The new signature of {tag} cannot be verified. The tag was not pushed")
    git("-c", "credential.helper=", "-c", f"credential.helper={CREDENTIALS}",
        "push", "origin", f"refs/tags/{tag}")
    print(f"{tag}: signed tag pushed at {revision}")


def main(args):
    if len(args) != 3 or args[0] not in ("sign", "verify") or not re.fullmatch("[0-9a-f]{40}", args[2]):
        raise SystemExit(__doc__)
    # A cancelled job must also remove the key.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    {"sign": sign, "verify": verify}[args[0]](args[1], args[2])


if __name__ == "__main__":
    main(sys.argv[1:])
