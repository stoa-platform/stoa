"""Signed release tags and SBOMs, exercised on real Git objects and workflow steps."""

import hashlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import pytest
import release_app_version
import release_sbom
import release_tag
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github/workflows"
TAG = "portal-v1.2.3"
NAME, EMAIL = "Release Signer", "1234+release-signer[bot]@users.noreply.github.com"
KEY_SETTINGS = ("RELEASE_SIGNING_KEY", "RELEASE_SIGNING_KEY_TYPE", "RELEASE_TAGGER_NAME", "RELEASE_TAGGER_EMAIL")

# Stands in for the GitHub CLI: serves one release from files and never overwrites an asset.
GH = """#!/usr/bin/env bash
set -euo pipefail
assets="$GH_STATE/assets"
case "$1 $2" in
  "api --paginate") jq -r "$5" "$GH_STATE/releases.json" ;;
  "api repos/stoa-platform/stoa/git/tags/"*)
    jq -n --arg sha "${2##*/}" --argjson verified "${GH_VERIFIED:-true}" \
      '{sha: $sha, verification: {verified: $verified, reason: "unknown_key"}}' ;;
  "release view") ls "$assets" | jq -R . | jq -s '{assets: map({name: .})}' | jq -r "$7" ;;
  "release download") cp "$assets/$5" "$7/" ;;
  "release upload") [ $# = 4 ] && [ ! -e "$assets/$(basename "$4")" ] && cp "$4" "$assets/" ;;
  "release create") [ "$6" = --verify-tag ] && cp "$4" "$5" "$assets/" ;;
  *) echo "unexpected gh $*" >&2; exit 1 ;;
esac
"""
IMAGE = "ghcr.io/stoa-platform/stoa-gateway@sha256:" + "a" * 64
# Serves the metadata from a file, so that a test can publish an archive with other contents.
HELM = f"""#!/usr/bin/env bash
case "$1" in
  lint) ;;
  package) mkdir -p "$4" && cp "$GH_STATE/packaged.tgz" "$4/stoa-platform-0.1.0.tgz" ;;
  show) [ "$2" = chart ] && [ -f "$3" ] && cat "$GH_STATE/metadata.yaml" ;;
  template) [ -f "$3" ] && echo 'image: "{IMAGE}"' ;;
  *) exit 1 ;;
esac
"""


def git(*args, **kwargs):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, **kwargs).stdout.strip()


def metadata(name="stoa-platform", version="0.1.0", app_version="2.0.0"):
    """Shaped like the output of helm show chart: sorted keys, and other names in nested lists."""
    return (f"apiVersion: v2\nappVersion: {app_version}\ndependencies:\n- name: other\n  version: 9.9.9\n"
            f"maintainers:\n- email: a@example.com\n  name: Someone\nname: {name}\nversion: {version}\n\n")


@pytest.fixture(scope="session")
def keys():
    """Real throwaway keys, created in a short path because GPG sockets limit its length."""
    root = Path(tempfile.mkdtemp(prefix="keys-", dir="/tmp"))
    result = {"root": root}

    def gpg(home, *args, **kwargs):
        return subprocess.run(["gpg", "--homedir", str(root / home), "--batch", "--pinentry-mode", "loopback", *args],
                              check=True, capture_output=True, text=True, **kwargs).stdout

    try:
        for name, passphrase in (("ssh", ""), ("other-ssh", ""), ("protected-ssh", "secret")):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", passphrase, "-C", "", "-f", str(root / name)],
                           check=True)
            result[name] = (root / name).read_text()
        for name, passphrase in (("gpg", ""), ("other-gpg", ""), ("protected-gpg", "secret")):
            (root / name).mkdir(0o700)
            secret = ["--passphrase", passphrase]
            gpg(name, *secret, "--quick-generate-key", f"{NAME} <{EMAIL}>", "ed25519", "sign", "never")
            result[name] = gpg(name, *secret, "--armor", "--export-secret-keys")
        result["public-gpg"] = gpg("gpg", "--armor", "--export")
        result["public-ssh"] = (root / "ssh.pub").read_text()
        result["two-gpg"] = result["gpg"] + result["other-gpg"]
        yield result
    finally:
        for name in ("gpg", "other-gpg", "protected-gpg"):
            subprocess.run(["gpgconf", "--homedir", str(root / name), "--kill", "all"], check=False)
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for key in [k for k in os.environ if k.startswith(("GIT_", "GNUPG", "SSH_", *KEY_SETTINGS))]:
        monkeypatch.delenv(key)
    tools, work = tmp_path / "bin", tmp_path / "work"
    tools.mkdir()
    install(tools / "gh", GH)
    runner = tempfile.mkdtemp(prefix="run-", dir="/tmp")
    monkeypatch.setenv("RUNNER_TEMP", runner)
    monkeypatch.setenv("GH_STATE", str(tmp_path))
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    git("init", "-q", "--bare", str(tmp_path / "origin.git"))
    git("init", "-q", "-b", "main", str(work))
    monkeypatch.chdir(work)
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    git("remote", "add", "origin", str(tmp_path / "origin.git"))
    git("commit", "-q", "--allow-empty", "-m", "one")
    git("push", "-q", "origin", "main")
    yield git("rev-parse", "HEAD")
    shutil.rmtree(runner, ignore_errors=True)


def install(path, script):
    path.write_text(script)
    path.chmod(0o755)


def settings(keys, kind="ssh", **changes):
    return {**dict(zip(KEY_SETTINGS, (keys[kind], kind, NAME, EMAIL), strict=True)), **changes}


def sign(tag, revision, values, workflow="release-please.yml", ref="refs/heads/main"):
    os.environ.update(values, GITHUB_WORKFLOW_REF=f"stoa-platform/stoa/.github/workflows/{workflow}@{ref}")
    try:
        release_tag.sign(tag, revision)
    finally:
        for name in (*KEY_SETTINGS, "GITHUB_WORKFLOW_REF"):
            os.environ.pop(name, None)


def assert_nothing_pushed():
    assert git("ls-remote", "--tags", "origin") == ""
    assert os.listdir(os.environ["RUNNER_TEMP"]) == []


def push_raw_tag(revision, signature, name=TAG, ref=TAG):
    body = f"object {revision}\ntype commit\ntag {name}\ntagger Test <test@example.com> 1 +0000\n\nrelease\n{signature}"
    sha = git("hash-object", "-t", "tag", "-w", "--stdin", input=body)
    git("push", "-q", "origin", f"{sha}:refs/tags/{ref}")
    return sha


@pytest.mark.parametrize("kind", ["ssh", "gpg"])
def test_regression_automated_tag_is_signed_by_the_configured_key_and_tagger(repo, keys, monkeypatch, kind):
    for name in ("NAME", "EMAIL", "DATE"):
        monkeypatch.setenv("GIT_COMMITTER_" + name, "1 +0000" if name == "DATE" else "other@example.com")
    config = Path(".git/config").read_bytes()
    sign(TAG, repo, settings(keys, kind))
    assert git("ls-remote", "origin", f"refs/tags/{TAG}^{{}}").split()[0] == repo
    git("tag", "-d", TAG)
    release_tag.verify(TAG, repo)
    assert re.search(rf"^tagger {re.escape(f'{NAME} <{EMAIL}>')} \d{{10}} ", git("cat-file", "tag", TAG), re.M)
    # Check with the public key only, independently of the code under test.
    if kind == "ssh":
        allowed = Path(os.environ["RUNNER_TEMP"], "allowed")
        allowed.write_text(f"{EMAIL} {keys['public-ssh']}")
        git("-c", f"gpg.ssh.allowedSignersFile={allowed}", "verify-tag", TAG)
        allowed.unlink()
    else:
        git("verify-tag", TAG, env={**os.environ, "GNUPGHOME": str(keys["root"] / "gpg")})
    assert Path(".git/config").read_bytes() == config
    assert os.listdir(os.environ["RUNNER_TEMP"]) == []


@pytest.mark.parametrize("kind", ["ssh", "gpg"])
def test_regression_signing_key_is_private_and_not_inherited(repo, keys, monkeypatch, tmp_path, kind):
    install(Path(".git/hooks/pre-push"), f"#!/bin/sh\nenv > '{tmp_path}/push'\n")
    run, seen = subprocess.run, []

    def record(command, **kwargs):
        env = kwargs.get("env") or dict(os.environ)
        assert not {"RELEASE_SIGNING_KEY"} & env.keys()
        assert not any(line in text for line in keys[kind].split("\n")[1:-2] if line
                       for text in (*command, *env.values()))
        if "-s" in command:
            home = Path(env["HOME"])
            assert "GH_TOKEN" not in env and home.stat().st_mode & 0o777 == 0o700
            if kind == "ssh":
                assert (home / "key").stat().st_mode & 0o777 == 0o600
        seen.append(command)
        return run(command, **kwargs)

    monkeypatch.setenv("GH_TOKEN", "token")
    monkeypatch.setattr(release_tag.subprocess, "run", record)
    sign(TAG, repo, settings(keys, kind))
    assert "GH_TOKEN=token" in (tmp_path / "push").read_text()
    assert "RELEASE_SIGNING_KEY=" not in (tmp_path / "push").read_text()
    assert [c for c in seen if c[0] == "gpgconf"] == ([("gpgconf", "--kill", "all")] if kind == "gpg" else [])


@pytest.mark.parametrize("kind", ["ssh", "gpg"])
def test_regression_signature_by_another_key_is_not_pushed(repo, keys, tmp_path, kind):
    other = keys["root"] / f"other-{kind}"
    if kind == "ssh":
        real = shutil.which("ssh-keygen")
        install(tmp_path / "bin/ssh-keygen", f"""#!/usr/bin/env bash
[ "$1 $2" = "-Y sign" ] && exec {real} -Y sign -n git -f {other} "${{@: -1}}"
exec {real} "$@"
""")
    else:
        real = shutil.which("gpg")
        install(tmp_path / "bin/gpg", f"""#!/usr/bin/env bash
[[ " $* " == *" -bsau "* ]] && GNUPGHOME={other} exec {real} --batch --status-fd=2 -bsa
exec {real} "$@"
""")
    with pytest.raises(SystemExit, match="cannot be verified. The tag was not pushed"):
        sign(TAG, repo, settings(keys, kind))
    assert_nothing_pushed()


@pytest.mark.parametrize("setting", KEY_SETTINGS)
@pytest.mark.parametrize("value", ["", " \n"])
def test_regression_missing_signing_setting_is_named(repo, keys, setting, value):
    with pytest.raises(SystemExit, match=f"{setting} is not set in the release-signing environment"):
        sign(TAG, repo, settings(keys, **{setting: value}))
    assert_nothing_pushed()


@pytest.mark.parametrize("setting, value", [
    ("RELEASE_SIGNING_KEY_TYPE", "x509"), ("RELEASE_SIGNING_KEY_TYPE", "SSH"),
    ("RELEASE_TAGGER_NAME", "A <b@example.com>"), ("RELEASE_TAGGER_NAME", "A\ntagger B"),
    ("RELEASE_TAGGER_NAME", "Ends with a comma,"), ("RELEASE_TAGGER_EMAIL", "nobody"),
    ("RELEASE_TAGGER_EMAIL", "a@example.com\n"), ("RELEASE_TAGGER_EMAIL", "*@example.com"),
    ("RELEASE_TAGGER_EMAIL", "a@example.com,b@example.com"),
])
def test_regression_invalid_signing_setting_is_named(repo, keys, setting, value):
    with pytest.raises(SystemExit, match=setting):
        sign(TAG, repo, settings(keys, **{setting: value}))
    assert_nothing_pushed()


@pytest.mark.parametrize("kind, key", [
    ("ssh", "gpg"), ("gpg", "ssh"), ("ssh", "protected-ssh"), ("gpg", "protected-gpg"),
    ("ssh", "public-ssh"), ("gpg", "public-gpg"), ("gpg", "two-gpg"),
])
def test_regression_unusable_signing_key_fails_without_an_unsigned_tag(repo, keys, capfd, kind, key):
    with pytest.raises(SystemExit, match="RELEASE_SIGNING_KEY"):
        sign(TAG, repo, settings(keys, kind, RELEASE_SIGNING_KEY=keys[key]))
    assert_nothing_pushed()
    assert git("tag") == ""
    output = "".join(capfd.readouterr())
    assert not any(line in output for line in keys[key].splitlines() if len(line) > 20)


def malform(key, case):
    """Damage a key like a bad copy and paste would. The body starts after the armor header and its blank line."""
    begin, *body, end = key.strip().split("\n")
    body = [line for line in body if line]
    if case == "corrupted":
        body[0] = body[0][::-1]
    elif case == "not UTF-8":
        body[0] += "\udcff"
    elif case == "one line":
        return "\t".join([begin, *body, end])
    return "\n".join([begin, ("\t" if case == "tabs" else "\n").join(body), end, ""])


@pytest.mark.parametrize("kind, case", [
    ("gpg", "no blank line"), ("gpg", "tabs"), ("gpg", "not UTF-8"),
    ("ssh", "corrupted"), ("ssh", "one line"), ("ssh", "not UTF-8"),
])
def test_regression_malformed_signing_key_never_reaches_the_logs(repo, keys, kind, case):
    env = {**os.environ, **settings(keys, kind, RELEASE_SIGNING_KEY=malform(keys[kind], case)),
           "GITHUB_WORKFLOW_REF": "stoa-platform/stoa/.github/workflows/release-please.yml@refs/heads/main"}
    # The pipes also receive what the tools started by the script write to inherited descriptors.
    result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/ci/release_tag.py"), "sign", TAG, repo],
                            env=env, capture_output=True)
    output = (result.stdout + result.stderr).decode(errors="replace")
    body = [line for line in keys[kind].splitlines() if line and not line.startswith("-----")]
    fragments = {line[i:i + 8] for line in body for i in range(max(1, len(line) - 7))}
    fragments |= {fragment[::-1] for fragment in fragments}
    leaked = sum(fragment in output for fragment in fragments)
    assert leaked == 0, f"{leaked} of {len(fragments)} key fragments are in the output"
    # Nothing else is shown: neither tool output nor a traceback.
    assert output == f"::error::RELEASE_SIGNING_KEY is not a usable {kind} private key without a passphrase\n"
    assert result.returncode == 1
    assert_nothing_pushed()
    assert git("tag") == ""


@pytest.mark.parametrize("change", [str.strip, lambda key: key.replace("\n", "\r\n")])
def test_regression_signing_key_survives_secret_formatting(repo, keys, change):
    sign(TAG, repo, settings(keys, RELEASE_SIGNING_KEY=change(keys["ssh"])))
    release_tag.verify(TAG, repo)


def test_regression_cancelled_signing_removes_the_key(repo, keys, tmp_path):
    real = shutil.which("ssh-keygen")
    install(tmp_path / "bin/ssh-keygen", f"""#!/usr/bin/env bash
[ "$1 $2" = "-Y sign" ] && touch '{tmp_path}/signing' && exec sleep 5
exec {real} "$@"
""")
    env = {**os.environ, **settings(keys),
           "GITHUB_WORKFLOW_REF": "stoa-platform/stoa/.github/workflows/release-please.yml@refs/heads/main"}
    process = subprocess.Popen([sys.executable, "-B", str(ROOT / "scripts/ci/release_tag.py"), "sign", TAG, repo], env=env)
    deadline = time.monotonic() + 20
    while not (tmp_path / "signing").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert list(Path(os.environ["RUNNER_TEMP"]).glob("sign-*/key"))
    process.send_signal(signal.SIGTERM)
    assert process.wait(20) != 0
    assert_nothing_pushed()


def test_regression_unsigned_and_keyless_tags_are_rejected(repo):
    git("push", "-q", "origin", f"{repo}:refs/tags/{TAG}")
    with pytest.raises(SystemExit, match="lightweight"):
        release_tag.verify(TAG, repo)
    keyless = "-----BEGIN SIGNED MESSAGE-----\nZmFrZQ==\n-----END SIGNED MESSAGE-----\n"
    for tag, signature in (("stoa-go-v1.2.3", ""), ("stoa-go-v1.2.4", keyless), ("helm-v1.2.3", keyless)):
        push_raw_tag(repo, signature, tag, tag)
        with pytest.raises(SystemExit, match="not signed with a GPG or SSH key"):
            release_tag.verify(tag, repo)


@pytest.mark.parametrize("case", ["name", "revision"])
def test_regression_signed_tag_must_name_itself_and_the_release_commit(repo, case):
    block = "-----BEGIN SSH SIGNATURE-----\nZmFrZQ==\n-----END SSH SIGNATURE-----\n"
    push_raw_tag(repo, block, name="portal-v1.2.2" if case == "name" else TAG)
    with pytest.raises(SystemExit, match="does not name itself"):
        release_tag.verify(TAG, "b" * 40 if case == "revision" else repo)


@pytest.mark.parametrize("kind", ["PGP", "SSH"])
@pytest.mark.parametrize("verified", [True, False])
@pytest.mark.parametrize("tag", [TAG, "v2.3.0"])
def test_regression_signature_must_be_verified_by_github(repo, monkeypatch, kind, verified, tag):
    sha = push_raw_tag(repo, f"-----BEGIN {kind} SIGNATURE-----\nZmFrZQ==\n-----END {kind} SIGNATURE-----\n", tag, tag)

    def github(cmd):
        assert cmd == ["gh", "api", f"repos/stoa-platform/stoa/git/tags/{sha}"]
        return json.dumps({"sha": sha, "verification": {"verified": verified, "reason": "unknown_key"}})

    monkeypatch.setattr(release_tag.subprocess, "check_output", github)
    if verified:
        release_tag.verify(tag, repo)
    else:
        with pytest.raises(SystemExit, match="unknown_key"):
            release_tag.verify(tag, repo)


def test_regression_workflows_only_sign_their_own_tags_from_main(repo, keys):
    assert release_tag.workflow_for("helm-v0.1.0") == "helm-release.yml"
    assert release_tag.workflow_for("stoa-gateway-v0.9.72") == "release-please.yml"
    with pytest.raises(SystemExit, match="Unsupported"):
        release_tag.workflow_for("demo")
    values = settings(keys)
    with pytest.raises(SystemExit, match="by a maintainer"):
        sign("v2.3.0", repo, values)
    with pytest.raises(SystemExit, match="only be signed by helm-release.yml on main"):
        sign("helm-v0.1.0", repo, values)
    with pytest.raises(SystemExit, match="only be signed by release-please.yml on main"):
        sign(TAG, repo, values, ref="refs/heads/other")
    assert_nothing_pushed()


def run_steps(name, outputs, stop=None, values=None):
    """Run the shell steps of a release workflow like the runner does, up to the one containing stop."""
    log = ""
    for step in yaml.safe_load((WORKFLOWS / name).read_text())["jobs"]["release"]["steps"]:
        run = step.get("run", "")
        if stop and stop in run:
            break
        condition = re.fullmatch(r"steps\.check_release\.outputs\.exists == '(\w+)'", step.get("if", ""))
        if not run or condition and condition[1] != outputs["check_release"]["exists"]:
            continue

        def render(text):
            text = text.replace("${{ github.token }}", "token")
            # A missing secret or variable is an empty string, as on the runner.
            text = re.sub(r"\$\{\{ (?:secrets|vars)\.(\w+) \}\}", lambda m: (values or {}).get(m[1], ""), text)
            return re.sub(r"\$\{\{ steps\.(\w+)\.outputs\.(\w+) \}\}", lambda m: outputs[m[1]][m[2]], text)

        output = Path(os.environ["GITHUB_OUTPUT"])
        output.write_text("")
        env = {**os.environ, **{k: render(v) for k, v in step.get("env", {}).items()}}
        result = subprocess.run(["bash", "-e", "-c", run.replace("/tmp/helm-release", os.environ["RUNNER_TEMP"] + "/chart")], env=env, capture_output=True, text=True)
        log += result.stdout + result.stderr
        if result.returncode:
            return result.returncode, log
        if "id" in step:
            outputs[step["id"]] = dict(line.split("=", 1) for line in output.read_text().splitlines())
    return 0, log


def write_chart(version="0.1.0", app_version='"2.0.0"'):
    chart = Path("charts/stoa-platform/Chart.yaml")
    chart.parent.mkdir(parents=True, exist_ok=True)
    chart.write_text(f"apiVersion: v2\nname: stoa-platform\nversion: {version}\nappVersion: {app_version}\n")


@pytest.mark.parametrize("on_main", [True, False])
def test_regression_platform_release_requires_a_commit_on_main(repo, tmp_path, monkeypatch, on_main):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("GITHUB_REF_NAME", "v2.3.0")
    if not on_main:
        git("checkout", "-q", "--detach")
        git("commit", "-q", "--allow-empty", "-m", "never merged")
    # Stops before the first repository script: nothing from the tagged commit may run earlier.
    code, log = run_steps("release.yml", {}, stop="scripts/")
    assert (code == 0) is on_main, log
    assert on_main or "not on main" in log


@pytest.mark.parametrize("version", ["0.1.0", "2.0.0", "1.2.3-rc.1", "1.2.3+build.5"])
def test_regression_chart_versions_accept_semver(repo, tmp_path, monkeypatch, version):
    assert release_app_version._SEMVER.fullmatch(version)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    outputs = {}
    write_chart(version, f'"{version}"')
    code, log = run_steps("helm-release.yml", outputs, stop="gh api")
    assert code == 0, log
    assert outputs["version"] == {"version": version, "app_version": version, "tag": f"helm-v{version}"}


@pytest.mark.parametrize("field", ["version", "app_version"])
@pytest.mark.parametrize("value", [
    "$(touch${IFS}injected)", "`id`", "2.0.0;id", '"2.0.0 $(id)"', "2.0", "v2.0.0", "01.0.0", "",
    "2.0.0\nversion: 9.9.9\nappVersion: 9.9.9",
])
def test_regression_chart_versions_reject_anything_else(repo, tmp_path, monkeypatch, field, value):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    write_chart(**{field: value})
    code, log = run_steps("helm-release.yml", {}, stop="gh api")
    assert code != 0 and "semantic version" in log
    assert (tmp_path / "output").read_text() == ""


def test_regression_release_workflows_never_interpolate_expressions_in_shell():
    for name in ("release.yml", "helm-release.yml"):
        steps = yaml.safe_load((WORKFLOWS / name).read_text())["jobs"]["release"]["steps"]
        assert not [s["name"] for s in steps if "${{" in s.get("run", "")]


@pytest.fixture
def chart_release(repo, keys, tmp_path, monkeypatch):
    """A published chart release whose signed tag is older than the commit that triggers the workflow."""
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("GITHUB_REPOSITORY", "stoa-platform/stoa")
    install(tmp_path / "bin/helm", HELM)
    (tmp_path / "metadata.yaml").write_text(metadata())
    write_chart()
    Path("scripts").symlink_to(ROOT / "scripts")
    git("add", "charts")
    git("commit", "-q", "-m", "chart")
    sign("helm-v0.1.0", git("rev-parse", "HEAD"), settings(keys), "helm-release.yml")
    # A later appVersion without a version bump must not be compared with the published archive.
    write_chart(app_version='"2.1.0"')
    git("add", "charts")
    git("commit", "-q", "-m", "later")
    git("push", "-q", "origin", "main")
    monkeypatch.setenv("GITHUB_SHA", git("rev-parse", "HEAD"))
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "stoa-platform-0.1.0.tgz").write_bytes(b"published chart")
    document = release_sbom.chart_sbom(b"published chart", "0.1.0", f"image: {IMAGE}\n")
    (assets / "helm-v0.1.0.spdx.json").write_text(json.dumps(document))
    (tmp_path / "releases.json").write_text(json.dumps([{"tag_name": "helm-v0.1.0", "draft": False}]))
    return assets


def published(assets):
    return {p.name: p.read_bytes() for p in assets.iterdir()}


def test_regression_existing_chart_release_is_verified_and_left_unchanged(chart_release):
    before = published(chart_release)
    code, log = run_steps("helm-release.yml", {})
    assert code == 0, log
    assert "signed tag verified" in log and "SBOM verified" in log
    assert published(chart_release) == before


def test_regression_existing_chart_release_receives_a_missing_sbom(chart_release):
    (chart_release / "helm-v0.1.0.spdx.json").unlink()
    archive = published(chart_release)
    code, log = run_steps("helm-release.yml", {})
    assert code == 0, log
    after = published(chart_release)
    raw = after.pop("helm-v0.1.0.spdx.json")
    assert after == archive
    release_sbom.verify_chart_sbom(raw, b"published chart", "0.1.0", f"image: {IMAGE}\n")


@pytest.mark.parametrize("case, message", [
    ("draft", "draft"), ("duplicate", "draft"), ("no archive", "archive"), ("other archive", "does not match"),
    ("other images", "does not match"), ("unsigned", "lightweight"), ("no tag", "helm-v0.1.0"),
    ("off main", "not on main"), ("other version", "does not contain chart version"), ("unverified", "unknown_key"),
])
def test_regression_inconsistent_chart_release_fails_without_changes(chart_release, keys, tmp_path, monkeypatch, case, message):
    tag, sbom = "helm-v0.1.0", chart_release / "helm-v0.1.0.spdx.json"
    release = {"tag_name": tag, "draft": case == "draft"}
    if case in ("draft", "duplicate"):
        (tmp_path / "releases.json").write_text(json.dumps([release, {**release, "draft": True}][:1 + (case != "draft")]))
    elif case == "no archive":
        (chart_release / "stoa-platform-0.1.0.tgz").unlink()
    elif case == "other archive":
        (chart_release / "stoa-platform-0.1.0.tgz").write_bytes(b"replaced")
    elif case == "other images":
        sbom.write_text(sbom.read_text().replace("a" * 64, "b" * 64))
    elif case == "unverified":
        monkeypatch.setenv("GH_VERIFIED", "false")
    else:
        git("push", "-q", "origin", f":refs/tags/{tag}")
        git("tag", "-d", tag)
        if case == "unsigned":
            git("push", "-q", "origin", f"HEAD~1:refs/tags/{tag}")
        elif case == "off main":
            sign(tag, git("commit-tree", "HEAD^{tree}", "-m", "never merged"), settings(keys), "helm-release.yml")
        elif case == "other version":
            sign(tag, git("rev-list", "--max-parents=0", "HEAD"), settings(keys), "helm-release.yml")
    before = published(chart_release)
    code, log = run_steps("helm-release.yml", {})
    assert code != 0 and message in log, log
    assert published(chart_release) == before


@pytest.mark.parametrize("sbom", ["attached", "missing"])
@pytest.mark.parametrize("change", [{"name": "other"}, {"version": "0.0.9"}, {"app_version": "2.1.0"}])
def test_regression_published_chart_archive_must_contain_the_tagged_metadata(chart_release, tmp_path, sbom, change):
    if sbom == "missing":
        (chart_release / "helm-v0.1.0.spdx.json").unlink()
    (tmp_path / "metadata.yaml").write_text(metadata(**change))
    before = published(chart_release)
    code, log = run_steps("helm-release.yml", {})
    assert code != 0 and "Chart archive has" in log, log
    assert published(chart_release) == before


@pytest.fixture
def new_chart(chart_release, tmp_path):
    """The first run for a chart version: neither the tag nor the release exists."""
    for name in published(chart_release):
        (chart_release / name).unlink()
    (tmp_path / "releases.json").write_text("[]")
    git("push", "-q", "origin", ":refs/tags/helm-v0.1.0")
    git("tag", "-d", "helm-v0.1.0")
    (tmp_path / "metadata.yaml").write_text(metadata(app_version="2.1.0"))
    with tarfile.open(tmp_path / "packaged.tgz", "w:gz") as archive:
        for name in ("LICENSE", "NOTICE"):
            Path(name).write_text(name)
            member = tarfile.TarInfo("stoa-platform/" + name)
            member.size = len(name)
            archive.addfile(member, io.BytesIO(name.encode()))
    return chart_release


def run_helm_release(monkeypatch, values):
    monkeypatch.setenv("GITHUB_WORKFLOW_REF", "stoa-platform/stoa/.github/workflows/helm-release.yml@refs/heads/main")
    return run_steps("helm-release.yml", {}, values=values)


@pytest.mark.parametrize("kind", ["ssh", "gpg"])
def test_regression_new_chart_release_is_signed_and_published_with_its_sbom(new_chart, keys, monkeypatch, kind):
    code, log = run_helm_release(monkeypatch, settings(keys, kind))
    assert code == 0, log
    assert "signed tag pushed" in log and "signed tag verified" in log
    assert set(published(new_chart)) == {"stoa-platform-0.1.0.tgz", "helm-v0.1.0.spdx.json"}


@pytest.mark.parametrize("case, message", [
    ("no key", "RELEASE_SIGNING_KEY is not set"), ("no settings", "is not set in the release-signing environment"),
    ("name", "Chart archive has name"), ("version", "Chart archive has version"),
    ("app_version", "Chart archive has appVersion"),
])
def test_regression_new_chart_release_fails_without_a_tag(new_chart, keys, tmp_path, monkeypatch, case, message):
    values = {"no key": settings(keys, RELEASE_SIGNING_KEY=""), "no settings": {}}.get(case, settings(keys))
    if not case.startswith("no "):
        (tmp_path / "metadata.yaml").write_text(metadata(**{"app_version": "2.1.0", case: "9.9.9"}))
    code, log = run_helm_release(monkeypatch, values)
    assert code != 0 and message in log, log
    assert git("ls-remote", "--tags", "origin") == ""
    assert published(new_chart) == {}


def test_regression_chart_metadata_reads_only_unindented_quoted_or_plain_keys():
    for quote in ("", '"', "'"):
        shown = metadata(version=f"{quote}0.1.0{quote}", app_version=f"{quote}2.0.0{quote}")
        release_sbom.check_chart_metadata(shown, "0.1.0", "2.0.0")
    for invalid in ("", "maintainers:\n- name: stoa-platform\n  version: 0.1.0\n  appVersion: 2.0.0\n",
                    metadata() + "version: 0.1.0\n", metadata(version="\"0.1.0'"), metadata(app_version="")):
        with pytest.raises(SystemExit, match="::error::Chart archive"):
            release_sbom.check_chart_metadata(invalid, "0.1.0", "2.0.0")


def test_regression_signing_key_reaches_only_the_signing_steps():
    signing = {}
    for path in WORKFLOWS.glob("*.yml"):
        text = path.read_text()
        assert "gitsign" not in text
        if not re.search("release-signing|RELEASE_SIGNING_KEY|RELEASE_TAGGER", text):
            continue
        workflow = yaml.safe_load(text)
        assert "RELEASE_" not in json.dumps(workflow.get("env", {}))
        for name, job in workflow["jobs"].items():
            steps = [s for s in job.get("steps", []) if "RELEASE_SIGNING_KEY" in json.dumps(s)]
            if not steps and "environment" not in job:
                continue
            assert len(steps) == 1 and "release_tag.py" in steps[0]["run"]
            assert job["environment"] == "release-signing"
            assert "github.ref == 'refs/heads/main'" in job["if"] and "||" not in job["if"]
            assert "RELEASE_SIGNING_KEY" not in json.dumps({k: v for k, v in job.items() if k != "steps"})
            assert "id-token" not in job["permissions"]
            assert {k: v for k, v in steps[0]["env"].items() if k in KEY_SETTINGS} == {
                k: "${{ " + ("secrets." if k == "RELEASE_SIGNING_KEY" else "vars.") + k + " }}" for k in KEY_SETTINGS}
            signing[path.name] = name
    # release.yml runs on a tag, so it can only verify.
    assert signing == {"release-please.yml": "release-please", "helm-release.yml": "release"}


def test_regression_platform_release_checks_the_tag_and_sbom_first():
    job = yaml.safe_load((WORKFLOWS / "release.yml").read_text())["jobs"]["release"]
    runs = [s.get("run", s.get("uses", "")) for s in job["steps"]]
    order = [next(i for i, run in enumerate(runs) if text in run) for text in (
        "release_tag.py verify", "syft scan", "action-gh-release",
    )]
    assert order == sorted(order)
    release = job["steps"][order[-1]]["with"]
    assert release["files"].endswith(".source.spdx.json") and release["fail_on_unmatched_files"] is True
    assert not any("if" in s or "continue-on-error" in s for s in job["steps"])


def test_regression_helm_release_signs_the_tag_and_attaches_the_sbom():
    steps = yaml.safe_load((WORKFLOWS / "helm-release.yml").read_text())["jobs"]["release"]["steps"]
    runs = [s.get("run", "") for s in steps]
    publish = next(run for run in runs if "gh release create" in run)
    assert "release_tag.py sign" in runs[runs.index(publish) - 1]
    assert publish.index("release_tag.py verify") < publish.index("gh release create")
    assert '"/tmp/helm-release/$TAG.spdx.json" --verify-tag' in publish
    assert "git tag" not in publish


def test_regression_chart_sbom_binds_the_archive_and_pinned_images():
    sha = "a" * 64
    manifests = f'spec:\n  - image: "ghcr.io/stoa-platform/portal@sha256:{sha}"\n    image: curlimages/curl:8.7.1@sha256:{sha}\n'
    document = release_sbom.chart_sbom(b"chart", "1.0.0", manifests)
    chart, *images = document["packages"]
    assert chart["checksums"][0]["checksumValue"] == hashlib.sha256(b"chart").hexdigest()
    assert [i["name"] for i in images] == ["curlimages/curl", "ghcr.io/stoa-platform/portal"]
    unpinned = manifests.replace(f"@sha256:{sha}", "")
    for invalid in ("", unpinned):
        with pytest.raises(SystemExit):
            release_sbom.chart_sbom(b"chart", "1.0.0", invalid)


def chart_document():
    manifests = f"image: {IMAGE}\nimage: curlimages/curl:8.7.1@sha256:{'b' * 64}\n"
    document = release_sbom.chart_sbom(b"chart", "1.0.0", manifests)
    document["creationInfo"]["created"] = "2026-01-02T03:04:05Z"
    return document, lambda raw: release_sbom.verify_chart_sbom(raw, b"chart", "1.0.0", manifests)


def test_regression_chart_sbom_may_only_differ_by_its_date():
    document, check = chart_document()
    check(json.dumps(document).encode())
    check(json.dumps(document, indent=4, sort_keys=True).encode())


@pytest.mark.parametrize("change", [
    lambda d: d["packages"][1]["checksums"][0].update(algorithm="SHA3-256"),
    lambda d: d.update(relationships=d["relationships"][:1]),
    lambda d: d["packages"][1]["externalRefs"][0].update(referenceLocator="pkg:oci/other@sha256%3A" + "a" * 64),
    lambda d: d.update(comment="extra"),
    lambda d: d["packages"][0].update(comment="extra"),
    lambda d: d["packages"][0].update(filesAnalyzed=0),
    lambda d: d["creationInfo"].update(creators=["Tool: other"]),
    lambda d: d["packages"].pop(),
])
def test_regression_chart_sbom_rejects_any_other_difference(change):
    document, check = chart_document()
    change(document)
    with pytest.raises(SystemExit, match="::error::Chart SBOM does not match"):
        check(json.dumps(document).encode())


@pytest.mark.parametrize("created", [None, "", 5, "yesterday", "2026-13-01T00:00:00Z", "2026-1-2T3:4:5Z",
                                     "2026-01-02T03:04:05Z\n"])
def test_regression_chart_sbom_requires_a_valid_creation_date(created):
    document, check = chart_document()
    if created is None:
        del document["creationInfo"]["created"]
    else:
        document["creationInfo"]["created"] = created
    with pytest.raises(SystemExit, match="::error::Chart SBOM"):
        check(json.dumps(document).encode())


@pytest.mark.parametrize("raw", [b"", b"{", b"[]", b"null", b"{}", b"\xff\xfe\xfa", b'{"creationInfo": 1}',
                                 pytest.param(b"[" * 100000, id="deeply-nested")])
def test_regression_malformed_chart_sbom_fails_cleanly(raw):
    with pytest.raises(SystemExit, match="::error::Chart SBOM"):
        chart_document()[1](raw)


def test_regression_chart_sbom_rejects_duplicate_keys():
    document, check = chart_document()
    raw = json.dumps(document)
    for key in ('"spdxVersion": ', '"algorithm": '):
        with pytest.raises(SystemExit, match="::error::Chart SBOM contains a duplicate key"):
            check(raw.replace(key, key + '"other", ' + key, 1).encode())


@pytest.mark.parametrize("change", [{"packages": []}, {"spdxVersion": "other"}, {"relationships": []}])
def test_regression_empty_source_sbom_is_rejected(change):
    document = {
        "spdxVersion": "SPDX-2.3",
        "packages": [{"SPDXID": "root", "name": "portal", "versionInfo": "1"}, {"SPDXID": "x", "name": "x"}],
        "relationships": [{"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                           "relatedSpdxElement": "root"}],
    }
    release_sbom.source_sbom(json.dumps(document).encode(), "portal", "1")
    with pytest.raises(SystemExit):
        release_sbom.source_sbom(json.dumps({**document, **change}).encode(), "portal", "1")
    with pytest.raises(SystemExit, match="no dependency"):
        release_sbom.source_sbom(json.dumps({**document, "packages": document["packages"][:1]}).encode(), "portal", "1")
