"""Exercise the release workflow's actual checks with synthetic GitHub responses."""

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import Mock, call, patch

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github/workflows"
FLOW = yaml.safe_load((WORKFLOWS / "release-please.yml").read_text())
JOBS = FLOW["jobs"]
SMOKE = yaml.safe_load((WORKFLOWS / "demo-smoke.yml").read_text())
PRODUCTS = ["control-plane-api", "control-plane-ui", "portal", "stoa-gateway"]
R = "a" * 40
VERSION = "1.2.3"
TAG = "stoa-go-v" + VERSION
COMPONENTS = {"stoa-go": VERSION}
CHILDREN = {"amd64": "sha256:" + "b" * 64, "arm64": "sha256:" + "c" * 64}
REFS = {p: f"ghcr.io/stoa-platform/{p}@sha256:" + "d" * 64 for p in PRODUCTS}
# Compose pins deliberately differ from the build proofs used for replay.
COMPOSE_PINS = {
    "control-plane-api": {"image": "ghcr.io/stoa-platform/control-plane-api@sha256:1111111111111111111111111111111111111111111111111111111111111111"},
    "control-plane-ui": {"image": "ghcr.io/stoa-platform/control-plane-ui@sha256:2222222222222222222222222222222222222222222222222222222222222222"},
    "portal": {"image": "ghcr.io/stoa-platform/portal@sha256:3333333333333333333333333333333333333333333333333333333333333333"},
    "stoa-gateway": {"image": "ghcr.io/stoa-platform/stoa-gateway@sha256:4444444444444444444444444444444444444444444444444444444444444444"},
}


def step(job, key):
    return next(s for s in JOBS[job]["steps"] if s.get("id") == key)


def test_regression_release_candidate_gate_requires_real_replay():
    replay = JOBS["demo-smoke-replay"]
    assert replay["needs"] == "candidate-manifest"
    assert replay["uses"] == "./.github/workflows/demo-smoke.yml"
    assert replay["with"] == {
        "revision": "${{ needs.candidate-manifest.outputs.revision }}",
        "images": "${{ needs.candidate-manifest.outputs.images }}",
    }
    assert not replay.keys() & {"steps", "if", "secrets"}
    call = SMOKE[True]["workflow_call"]
    assert set(call["inputs"]) == set(replay["with"])
    assert set(call["outputs"]) == {"observed_revision", "observed_images"}
    gate = JOBS["release-gate"]
    assert set(gate["needs"]) == {"candidate-manifest", "resolve-candidate", "demo-smoke-replay"}
    assert gate["if"] == "needs.demo-smoke-replay.result == 'success'"
    for key in call["outputs"]:
        assert step("release-gate", "gate")["env"][key.upper()] == (
            "${{ needs.demo-smoke-replay.outputs." + key + " }}"
        )
    creator = JOBS["release-please"]
    assert creator["needs"] == "release-gate"
    assert creator["if"] == "needs.release-gate.result == 'success' && github.ref == 'refs/heads/main'"
    assert creator["env"]["META"] == "${{ needs.release-gate.outputs.authorized }}"
    assert gate["outputs"]["authorized"] == "${{ steps.gate.outputs.authorized }}"
    assert step("release-please", "release")["if"] == "steps.preflight.outputs.create == 'true'"
    for job, key, phase in (("release-gate", "gate", "gate"),
                            ("release-please", "preflight", "preflight"),
                            ("release-please", "verified", "created")):
        assert step(job, key)["env"]["PHASE"] == phase
        assert "if" not in step(job, key)
        assert step(job, "resolve") == step("resolve-candidate", "resolve")
    assert creator["steps"].index(step("release-please", "preflight")) < creator["steps"].index(
        step("release-please", "release")
    )
    for job in JOBS.values():
        assert "continue-on-error" not in job
        assert "always()" not in str(job)
        assert all("continue-on-error" not in s for s in job.get("steps", []))
    assert [k for k, v in JOBS.items() if v.get("secrets") == "inherit"] == ["trigger-goreleaser"]


def test_ac1_maintenance_and_creation_are_separate():
    assert FLOW[True] == {
        "push": {"branches": ["main"], "paths": [".release-please-manifest.json"]},
        "schedule": [{"cron": "0 */2 * * *"}],
        "workflow_dispatch": {"inputs": {"replay_pending": {
            "description": "Rebuild and qualify merged pending releases at the tip of main",
            "required": False, "default": False, "type": "boolean",
        }}},
    }
    assert FLOW["concurrency"]["cancel-in-progress"] is False
    assert FLOW["concurrency"]["group"].startswith("release-")
    assert JOBS["resolve-candidate"]["needs"] == "maintain-release-pr"
    assert JOBS["maintain-release-pr"]["if"] == (
        "github.event_name != 'workflow_dispatch' || inputs.replay_pending != true || github.ref == 'refs/heads/main'"
    )
    assert JOBS["resolve-candidate"]["if"] == (
        "github.event_name == 'push' || (github.event_name == 'workflow_dispatch' && "
        "inputs.replay_pending == true && github.ref == 'refs/heads/main')"
    )
    assert step("resolve-candidate", "resolve")["env"]["REPLAY_PENDING"] == "${{ inputs.replay_pending == true }}"
    assert JOBS["resolve-candidate"]["outputs"]["pulls"] == "${{ steps.resolve.outputs.pulls }}"
    actions = [(name, i, s) for name, job in JOBS.items()
               for i, s in enumerate(job.get("steps", []))
               if s.get("uses", "").startswith("googleapis/release-please-action@")]
    # A second manifest-wide action could tag another pending PR before its replay.
    assert [name for name, _, _ in actions] == ["maintain-release-pr"]
    maintenance, index, action = actions[0]
    token = "${{ secrets.RELEASE_PLEASE_TOKEN }}"
    assert action["uses"].endswith("@551209b7dd10cb61b2fbcdce28aa097d1e689759")
    assert action["with"] == {
        "token": token,
        "config-file": "release-please-config.json",
        "manifest-file": ".release-please-manifest.json",
        "skip-github-release": True,
    }
    steps = JOBS["release-please"]["steps"]
    release = step("release-please", "release")
    assert release["env"] == {
        "GH_TOKEN": token, "PLAN": "${{ steps.preflight.outputs.plan }}",
        "RELEASE_SIGNING_KEY": "${{ secrets.RELEASE_SIGNING_KEY }}",
        **{k: "${{ vars." + k + " }}" for k in ("RELEASE_SIGNING_KEY_TYPE", "RELEASE_TAGGER_NAME", "RELEASE_TAGGER_EMAIL")},
    }
    for name, i in [(maintenance, index), ("release-please", steps.index(release))]:
        check = JOBS[name]["steps"][i - 1]
        assert check["env"] == {"RELEASE_PLEASE_TOKEN": token}
        result = subprocess.run(["bash", "-ec", check["run"]], env={"RELEASE_PLEASE_TOKEN": ""},
                                capture_output=True, text=True)
        assert result.returncode and "RELEASE_PLEASE_TOKEN" in result.stdout + result.stderr


def test_ac1_later_push_cannot_replace_the_pending_merge_run():
    # GitHub keeps only one pending run per group. B must not evict A.
    assert "${{ github.sha }}" in FLOW["concurrency"]["group"]
    for job in ("resolve-candidate", "candidate-manifest", "release-gate", "release-please"):
        assert JOBS[job]["steps"][0]["with"]["ref"] == "${{ github.sha }}"
    assert JOBS["maintain-release-pr"]["concurrency"] == {
        "group": "release-please-${{ github.ref }}", "cancel-in-progress": True,
    }
    assert JOBS["release-please"]["concurrency"] == {
        "group": "release-creation-${{ github.ref }}", "cancel-in-progress": False,
    }


class Output(io.StringIO):
    def close(self):
        pass  # Inspect the runner's output after the workflow step exits.


def execute(job, key, **values):
    script = step(job, key)
    assert script["shell"] == "python"
    env = dict(GITHUB_REPOSITORY="example/repo", GITHUB_SHA=values.pop("GITHUB_SHA", R), GITHUB_RUN_ID="42",
               GITHUB_RUN_ATTEMPT="2", GITHUB_OUTPUT="out", GITHUB_STEP_SUMMARY="summary",
               RUNNER_TEMP="/runner", **values)
    env.setdefault("GITHUB_EVENT_NAME", "push")
    env.setdefault("GITHUB_REF", "refs/heads/main")
    output = Output()
    with patch.dict(os.environ, env, clear=True), patch.dict(sys.modules), patch.object(
        sys, "path", [str(ROOT / "scripts/ci"), *sys.path]
    ), patch("builtins.open", side_effect=lambda path, *a, **k: output if path == "out" else Output()):
        exec(compile(script["run"], key, "exec"), {})
    lines = iter(output.getvalue().splitlines())
    result = {}
    for line in lines:
        if "<<" in line:
            name, marker = line.split("<<")
            result[name] = "\n".join(iter(lambda: next(lines), marker))
        else:
            name, result_value = line.split("=", 1)
            result[name] = result_value
    return result


@pytest.mark.parametrize("case", ["empty", "valid", "stale", "duplicate", "version", "incomplete", "wrong-base", "malformed"])
def test_ac1_detect_pending_at_revision(case):
    pr = {"merge_commit_sha": R, "title": "chore(main): release stoa-go " + VERSION,
          "base": {"ref": "main"}, "merged_at": "today"}
    issue = {"number": 123, "pull_request": {"merged_at": "today"}}
    page = [] if case == "empty" else [issue] * (2 if case == "duplicate" else 1)
    if case == "stale":
        pr["merge_commit_sha"] = "0" * 40
    if case == "version":
        pr["title"] += "0"
    if case == "wrong-base":
        pr["base"]["ref"] = "develop"
    if case == "malformed":
        pr["merge_commit_sha"] = "not-a-sha"
    if case == "incomplete":
        del pr["merge_commit_sha"]

    def github(cmd, **kwargs):
        if cmd[0] == "git":
            return R
        if "--paginate" in cmd:
            assert "autorelease" in str(cmd) and "--slurp" in cmd
            return json.dumps([[], page])
        return json.dumps(pr)

    config = (ROOT / "release-please-config.json").read_text()
    with patch.object(Path, "read_text", side_effect=[config, json.dumps(COMPONENTS)]), \
            patch("subprocess.check_output", github):
        if case in {"empty", "valid"}:
            out = execute("resolve-candidate", "resolve")
            assert out["present"] == str(bool(page)).lower()
            assert json.loads(out["components"]) == (COMPONENTS if page else {})
            assert json.loads(out["tags"]) == ([TAG] if page else [])
        else:
            with pytest.raises((ValueError, KeyError, SystemExit)):
                execute("resolve-candidate", "resolve")


@pytest.mark.parametrize("job", ["resolve-candidate", "release-gate", "release-please"])
@pytest.mark.parametrize("sha,blocking_pr", [(R, None), ("b" * 40, 1), ("c" * 40, 2)])
def test_regression_cab_3022_concurrent_pending_merges(job, sha, blocking_pr):
    # A can retry after B merges. B and an ordinary push C must not skip earlier pending releases.
    merges = {"1": (R, "control-plane-api"), "2": ("b" * 40, "portal")}

    def github(cmd, **kwargs):
        if cmd[0] == "git":
            return sha
        if "--paginate" in cmd:
            return json.dumps([[{"number": n, "pull_request": {}}] for n in (2, 1)])
        if "/compare/" in cmd[2]:
            other = cmd[2].split("...")[1].split("?")[0]
            assert other in {R, "b" * 40} and other != sha
            assert cmd[2].startswith(f"repos/example/repo/compare/{sha}...")
            assert cmd[-2:] == ["--jq", ".status"]
            history = [R, "b" * 40, "c" * 40]
            return "ahead" if history.index(other) > history.index(sha) else "behind"
        commit, name = merges[cmd[-1].split("/")[-1]]
        return json.dumps({"merge_commit_sha": commit, "base": {"ref": "main"}, "merged_at": "today",
                           "title": f"chore(main): release {name} {VERSION}"})

    versions = {"control-plane-api": VERSION, "portal": "1.2.2" if sha == R else VERSION}
    config = (ROOT / "release-please-config.json").read_text()
    with patch.object(Path, "read_text", side_effect=[config, json.dumps(versions)]), \
            patch("subprocess.check_output", github):
        if blocking_pr:
            merge, _ = merges[str(blocking_pr)]
            with pytest.raises(SystemExit, match=f"pending PR #{blocking_pr} at {merge}.*behind.*{sha}"):
                execute(job, "resolve", GITHUB_SHA=sha)
            return
        out = execute(job, "resolve", GITHUB_SHA=sha)
    assert out["revision"] == sha
    assert out["present"] == "true"
    assert json.loads(out["components"]) == {"control-plane-api": VERSION}
    assert json.loads(out["tags"]) == [f"control-plane-api-v{VERSION}"]
    assert json.loads(out["pulls"]) == [1]


@pytest.mark.parametrize("status", ["diverged", "identical", "", "unknown", None])
def test_ac1_reject_unrelated_or_unverified_merge_even_with_a_valid_candidate(status):
    def github(cmd, **kwargs):
        if cmd[0] == "git":
            return R
        if "--paginate" in cmd:
            return json.dumps([[{"number": n, "pull_request": {}} for n in (1, 2)]])
        if "/compare/" in cmd[2]:
            if status is None:
                raise subprocess.CalledProcessError(1, cmd)
            return status
        return json.dumps({"merge_commit_sha": R if cmd[2].endswith("/1") else "d" * 40,
                           "base": {"ref": "main"}, "merged_at": "today",
                           "title": f"chore(main): release stoa-go {VERSION}"})

    config = (ROOT / "release-please-config.json").read_text()
    with patch.object(Path, "read_text", side_effect=[config, json.dumps(COMPONENTS)]), \
            patch("subprocess.check_output", github), pytest.raises(SystemExit, match=f"pending PR #2.*{R}"):
        execute("resolve-candidate", "resolve")


@pytest.mark.parametrize("event,ref,flag", [
    ("workflow_dispatch", "refs/heads/main", "false"),
    ("workflow_dispatch", "refs/heads/main", ""),
    ("workflow_dispatch", "refs/heads/other", "true"),
    ("workflow_dispatch", "refs/tags/main", "true"),
    ("schedule", "refs/heads/main", "true"),
])
def test_no_resolution_without_explicit_main_replay(event, ref, flag):
    with patch("subprocess.check_output") as command, pytest.raises(SystemExit, match="Unsupported release event"):
        execute("resolve-candidate", "resolve", GITHUB_EVENT_NAME=event, GITHUB_REF=ref, REPLAY_PENDING=flag)
    command.assert_not_called()


@pytest.mark.parametrize("job", ["resolve-candidate", "release-gate", "release-please"])
@pytest.mark.parametrize("case", ["behind", "equal", "identical", "ahead", "diverged", "unknown",
                                  "duplicate", "version", "missing"])
def test_dispatch_rechecks_pending_releases_at_head(job, case):
    versions = {"stoa-gateway": "0.9.64", "control-plane-ui": "1.16.0"}
    merges = {4149: ("6c3a8cec" * 5, "stoa-gateway"), 4150: ("eda2d31f" * 5, "control-plane-ui")}
    if case == "duplicate":
        merges[4150] = (merges[4150][0], "stoa-gateway")
    head = merges[4150][0] if case == "equal" else R
    manifest = versions.copy()
    if case == "version":
        manifest["control-plane-ui"] = "1.17.0"
    if case == "missing":
        del manifest["stoa-gateway"]

    def github(cmd, **kwargs):
        if cmd[0] == "git":
            return head
        if "--paginate" in cmd:
            return json.dumps([[{"number": n, "pull_request": {}}] for n in merges])
        if "/compare/" in cmd[2]:
            merge = cmd[2].split("...")[1].split("?")[0]
            assert cmd[2].startswith(f"repos/example/repo/compare/{head}...") and merge != head
            if merge == merges[4150][0] and case in {"identical", "ahead", "diverged", "unknown"}:
                return case
            return "behind"
        merge, name = merges[int(cmd[2].split("/")[-1])]
        return json.dumps({"merge_commit_sha": merge, "merged_at": "today", "base": {"ref": "main"},
                           "title": f"chore(main): release {name} {versions[name]}"})

    def resolve():
        return execute(job, "resolve", GITHUB_EVENT_NAME="workflow_dispatch", REPLAY_PENDING="true", GITHUB_SHA=head)

    config = (ROOT / "release-please-config.json").read_text()
    with patch.object(Path, "read_text", side_effect=[config, json.dumps(manifest)]), \
            patch("subprocess.check_output", github):
        if case in {"duplicate", "version", "missing", "ahead", "diverged", "unknown"}:
            reason = "Unexpected component or version" if case in {"duplicate", "version", "missing"} else case
            with pytest.raises(SystemExit, match=reason):
                resolve()
            return
        out = resolve()
    assert out["present"] == "true" and out["revision"] == head
    assert json.loads(out["components"]) == versions
    assert json.loads(out["tags"]) == ["control-plane-ui-v1.16.0", "stoa-gateway-v0.9.64"]
    assert json.loads(out["pulls"]) == [4149, 4150]


def test_ac2_build_selection_and_dependencies():
    build = JOBS["build-candidate-images"]
    assert build["needs"] == "resolve-candidate"
    assert build["if"] == "needs.resolve-candidate.outputs.present == 'true'"
    assert build["uses"] == "./.github/workflows/docker-publish.yml"
    assert build["with"] == {"services": ",".join(PRODUCTS)}
    producer = JOBS["candidate-manifest"]
    assert set(producer["needs"]) == {"resolve-candidate", "build-candidate-images"}
    assert "if" not in producer
    assert step("candidate-manifest", "upload")["with"]["name"] == "release-candidate"
    assert set(producer["outputs"]) == {"artifact_id", "attempt", "json_sha", "text_sha", "revision", "images", "sboms"}


def spdx(name, version="", digest=None, **extra):
    root = {"SPDXID": "SPDXRef-root", "name": name, "versionInfo": version}
    if digest:
        root["checksums"] = [{"algorithm": "SHA256", "checksumValue": digest.removeprefix("sha256:")}]
    return json.dumps({
        "spdxVersion": "SPDX-2.3", "packages": [root, {"SPDXID": "SPDXRef-dependency", "name": "dependency"}],
        "relationships": [{"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                           "relatedSpdxElement": "SPDXRef-root"}], **extra,
    }).encode()


def image_evidence(name):
    children = {arch: spdx(name, digest=digest) for arch, digest in CHILDREN.items()}
    links = [{"externalDocumentId": "DocumentRef-" + arch, "checksum": {
        "algorithm": "SHA256", "checksumValue": hashlib.sha256(raw).hexdigest()}} for arch, raw in children.items()]
    return {**children, "index": spdx(name, digest=REFS[name].split("@")[1], externalDocumentRefs=links)}


def produce(case="valid", components=COMPONENTS):
    docs = {}
    sources = {f"source-{k}.json": spdx(k, v) for k, v in components.items()}
    if case == "no-source-sbom":
        sources = {}
    if case == "stale-source-sbom":
        sources = {name: raw.replace(VERSION.encode(), b"1.2.2") for name, raw in sources.items()}

    def source(path):
        if path.name not in sources:
            raise FileNotFoundError(path)
        return sources[path.name]

    repos = json.loads(next(s["env"]["PRODUCT_REPOS"] for s in SMOKE["jobs"]["demo-smoke"]["steps"]
                            if "PRODUCT_REPOS" in s.get("env", {})))
    artifacts = [{"id": i, "name": "published-" + name, "created_at": "2026-01-02", "expired": False}
                 for i, name in enumerate(PRODUCTS)]
    if case == "missing":
        artifacts.pop()
    elif case == "duplicate":
        artifacts.append(artifacts[0])
    elif case == "old":
        artifacts[0]["created_at"] = "2025-01-01"

    def query(cmd, **kwargs):
        if cmd[0] == "docker":
            assert "--profile" in cmd and "demo" in cmd
            return json.dumps({"services": {s: COMPOSE_PINS[r] for s, r in repos.items()}})
        if "/attempts/" in cmd[-1]:
            return '{"run_started_at":"2026-01-01"}'
        if "--paginate" in cmd:
            return json.dumps([{"artifacts": artifacts}])
        name = PRODUCTS[int(cmd[-1].split("/")[-2])]
        proof = {"revision": R, "ref": REFS[name], "children": CHILDREN}
        if name == PRODUCTS[0]:
            if case == "revision":
                proof["revision"] = "f" * 40
            proof["ref"] = {
                "other": REFS["portal"], "short": REFS[name][:-1], "empty": "",
                "floating": "ghcr.io/stoa-platform/control-plane-api:main",
                "child": REFS[name].split("@")[0] + "@" + CHILDREN["arm64"],
            }.get(case, proof["ref"])
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as files:
            files.writestr("evidence/publication.json", json.dumps(proof))
            for kind, raw in image_evidence(name).items():
                if case == "other-image-sbom" and kind == "arm64":
                    raw = image_evidence(name)["amd64"]
                if case == "unlinked-image-sbom" and kind == "arm64":
                    raw += b"\n"
                if not (case == "no-image-sbom" and kind == "index"):
                    files.writestr(f"evidence/{kind}.spdx.json", raw)
            if case == "two-files":
                files.writestr("other/publication.json", json.dumps(proof))
        return archive.getvalue()

    with patch("subprocess.check_output", query), patch("subprocess.run"), patch.object(
        Path, "write_bytes", lambda path, data: docs.update({path.name: data})
    ), patch.object(Path, "read_bytes", source):
        out = execute("candidate-manifest", "manifest", REVISION="" if case == "no-sha" else R,
                      COMPONENTS=json.dumps(components), FIRST_ATTEMPT="1",
                      TAGS=json.dumps(sorted(f"{k}-v{v}" for k, v in components.items())))
    return dict(out, attempt="1", artifact_id="42"), docs


@pytest.mark.parametrize("case", ["missing", "duplicate", "two-files", "revision", "old", "other",
                                  "short", "floating", "child", "empty", "no-sha"])
def test_ac2_reject_invalid_publication(case):
    with pytest.raises(SystemExit):
        produce(case)


@pytest.mark.parametrize("case", ["no-source-sbom", "stale-source-sbom", "no-image-sbom", "other-image-sbom",
                                  "unlinked-image-sbom"])
def test_regression_release_requires_valid_sboms(case):
    with pytest.raises((SystemExit, FileNotFoundError)):
        produce(case, {"portal": VERSION})


def test_regression_release_sboms_cover_each_component():
    meta, docs = produce(components={"stoa-go": VERSION, "portal": VERSION})
    portal = "portal-v" + VERSION
    assert {tag: set(files) for tag, files in json.loads(meta["sboms"]).items()} == {
        TAG: {TAG + ".source.spdx.json"},
        portal: {f"{portal}.{kind}.spdx.json" for kind in ("source", "image-amd64", "image-arm64", "image-index")},
    }
    assert docs[portal + ".image-arm64.spdx.json"] == image_evidence("portal")["arm64"]
    assert "${{ runner.temp }}/*.spdx.json" in step("candidate-manifest", "upload")["with"]["path"].splitlines()


def test_ac2_go_only_still_qualifies_four_indexes():
    meta, docs = produce()
    assert json.loads(docs["release-candidate.json"]) == {
        "revision": R, "components": COMPONENTS, "images": REFS,
    }
    block = meta["images"]
    assert block.count(" built ") == 9
    assert "image stoa-gateway-staging built " + REFS["stoa-gateway"] in block
    assert docs["release-candidate.txt"] == f"revision {R}\ntag {TAG}\n{block}\n".encode()


def test_ac3_pr_replays_through_the_release_smoke_call():
    workflow = yaml.safe_load((WORKFLOWS / "demo-candidate-smoke.yml").read_text())
    assert set(workflow[True]) == {"pull_request"}
    assert ".github/workflows/release-please.yml" in workflow[True]["pull_request"]["paths"]
    assert workflow["permissions"] == {"contents": "read"}
    jobs = workflow["jobs"]
    assert jobs["demo-smoke-replay"] == JOBS["demo-smoke-replay"]
    check = jobs["compare"]
    assert set(check["needs"]) == {"candidate-manifest", "demo-smoke-replay"}
    for key in ("observed_revision", "observed_images"):
        assert check["steps"][0]["env"][key.upper()] == step("release-gate", "gate")["env"][key.upper()]


def test_ac3_real_smoke_is_mandatory():
    smoke = SMOKE["jobs"]["demo-smoke"]
    assert smoke["env"]["STOA_DISABLE_AUTH"] == "false"
    assert smoke["env"]["MOCK_MODE"] == "none"
    assert smoke["env"]["DRY_RUN_CONTRACT"] == "0"
    real = next(s for s in smoke["steps"] if s["name"] == "Run real demo smoke")
    assert not real.keys() & {"continue-on-error", "if"}
    for required in ("bash -n scripts/demo-smoke-test.sh", "./scripts/demo-smoke-test.sh --no-observability-ui",
                     "Verdict: REAL_PASS — DEMO READY", "UAC AT-0 AT-1 AT-2 AT-3 AT-4 AT-4b AT-5 AT-LLM",
                     "run_smoke MCP AT-MCP"):
        assert required in real["run"]
    assert "if not images" in step("candidate-manifest", "manifest")["run"]


@pytest.mark.parametrize("include_negative", [True, False])
def test_smoke_requires_explicit_negative_pass(tmp_path, include_negative):
    steps = SMOKE["jobs"]["demo-smoke"]["steps"]
    script = next(s["run"] for s in steps if s["name"] == "Run real demo smoke")
    verifier = script[script.index("verify_smoke()"):].split("\n}", 1)[0] + "\n}"
    log = tmp_path / "smoke.log"
    log.write_text("MOCK_MODE=none\nDRY_RUN_CONTRACT=0\n[PASS] AT-4\n"
                   + ("[PASS] AT-4b\n" if include_negative else "")
                   + "Verdict: REAL_PASS — DEMO READY\n")
    result = subprocess.run(
        ["bash", "-o", "pipefail", "-c", verifier + "\nverify_smoke 0 AT-4 AT-4b"],
        env={"SMOKE_LOG": str(log), "REPORT": os.devnull, "GITHUB_STEP_SUMMARY": os.devnull},
        capture_output=True, text=True,
    )
    assert result.returncode == (0 if include_negative else 1), result.stderr
    if not include_negative:
        assert "Missing mandatory PASS for AT-4b" in result.stdout


def verify(case="valid", phase="gate", created=None, *, listing=None):
    components = dict(COMPONENTS)
    if case in {"partial", "multiple"}:
        components["portal"] = VERSION
    meta, docs = produce(components=components)
    lines = [row.removeprefix("image ").replace(" built ", " ") for row in meta["images"].splitlines()]
    observations = {
        "missing": lines[:-1], "extra": lines + ["extra " + REFS["portal"]],
        "duplicate": lines[:-1] + lines[:1], "empty": [], "digest": [lines[0][:-1] + "a", *lines[1:]],
    }.get(case, lines)
    if case == "hash":
        meta["json_sha"] = "0" * 64
    if case == "text":
        meta["text_sha"] = "0" * 64
    if case == "input":
        meta["images"] += " "
    if case == "sbom-content":
        docs[TAG + ".source.spdx.json"] += b" "
    if case == "sbom-coverage":
        meta["sboms"] = json.dumps({TAG: {}})
    if case == "full-rerun":
        meta["attempt"] = "2"
    resumed = case in ("resume", "asset", "published", "partial", "full-rerun", "no-attached-sbom")
    action = {"stoa-go--" + k: v for k, v in {
        "release_created": "true", "version": VERSION, "tag_name": TAG, "id": "10",
    }.items()}
    if case == "wrong-output":
        action["stoa-go--version"] = "0.0.0"
    if case == "extra-output":
        action["portal--release_created"] = "true"
    if resumed:
        action = {}
    if case == "partial":
        action = {"portal--release_created": "true", "portal--version": VERSION,
                  "portal--tag_name": "portal-v" + VERSION, "portal--id": "11"}
    existing = {TAG: 10} if resumed else {}
    uploads = []
    main = "e" * 40 if case in {"advanced", "diverged", "config-drift", "version-drift", "other-merge"} else R
    fetched = False

    def remote(cmd, **kwargs):
        nonlocal fetched
        if cmd[1] == "fetch":
            assert cmd[-2:] == ["origin", "refs/heads/main"]
            fetched = case != "fetch-error"
            return subprocess.CompletedProcess(cmd, 0 if fetched else 128)
        if cmd[1] == "merge-base":
            assert cmd[2:] == ["--is-ancestor", R, main]
            return subprocess.CompletedProcess(cmd, int(case == "diverged"))
        if cmd[1] == "diff":
            assert cmd[2:] == ["--quiet", R, main, "--", "release-please-config.json"]
            return subprocess.CompletedProcess(cmd, int(case == "config-drift"))
        assert cmd[1] == "ls-remote" and "--tags" in cmd
        ref = cmd[-2]
        sha = "b" * 40 if case == "tag" else R
        status = 128 if case == "error" else 0
        if case == "multiple" and phase == "preflight":
            return subprocess.CompletedProcess(cmd, 2, "")
        if case == "absent" or (phase == "preflight" and (case in {"advanced", "other-merge"} or "portal-v" in ref)):
            return subprocess.CompletedProcess(cmd, 2, "")
        if case == "lightweight":
            return subprocess.CompletedProcess(cmd, status, f"{sha}\t{ref}\n")
        return subprocess.CompletedProcess(cmd, status, f"{'b' * 40}\t{ref}\n{sha}\t{ref}^{{}}\n")

    def github(cmd, **kwargs):
        if cmd[0] == "git":
            if cmd[1] == "show":
                assert fetched and cmd[2:] == [main + ":.release-please-manifest.json"]
                versions = dict(components)
                if case == "version-drift":
                    versions["stoa-go"] = "1.2.4"
                if case == "other-merge":
                    versions["portal"] = "2.0.0"
                return json.dumps(versions)
            assert fetched and cmd[1:] == ["rev-parse", "FETCH_HEAD"]
            return main + "\n"
        if "--method" in cmd:
            name = Path(cmd[-1]).name
            uploads.append(name)
            return json.dumps({"name": name, "id": list(docs).index(name)})
        if "/assets/" in cmd[-1]:
            return b"mismatch" if case == "asset" else list(docs.values())[int(cmd[-1].split("/")[-1])]
        if "/assets?" in cmd[-1]:
            attached = resumed and "/10/assets" in cmd[-1]
            return json.dumps([[{"name": name, "id": i} for i, name in enumerate(docs)
                                if case != "no-attached-sbom" or not name.endswith(".spdx.json")] if attached else []])
        if listing is not None:
            assert cmd[2:] == ["--paginate", "--slurp", "repos/example/repo/releases?per_page=100"]
            return listing()
        draft = {"tag_name": TAG, "id": 10, "draft": case != "published", "target_commitish": R}
        if case in {"partial", "multiple"} and phase == "created":
            return json.dumps([[draft], [dict(draft, id=11, tag_name="portal-v" + VERSION)]])
        return json.dumps([[draft] if resumed or phase == "created" else []])

    job, key = ("release-gate", "gate") if phase == "gate" else (
        "release-please", "verified" if phase == "created" else "preflight"
    )
    with patch.object(Path, "read_bytes", lambda path: docs[path.name]), \
            patch("subprocess.run", remote), patch("subprocess.check_output", github):
        tags = sorted(f"{k}-v{v}" for k, v in components.items())
        result = execute(job, key, META=json.dumps(meta), PHASE=phase,
                         COMPONENTS=json.dumps(components), TAGS=json.dumps(tags),
                         PENDING=json.dumps([] if case == "changed" else sorted(set(tags) - existing.keys())),
                         OBSERVED_REVISION={"no-revision": "", "stale": "f" * 40}.get(case, R),
                         OBSERVED_IMAGES="\n".join(observations), PREVIOUS=json.dumps(existing),
                         ACTION=json.dumps(action if created is None else created))
    return result, uploads


@pytest.mark.parametrize("case", ["missing", "extra", "duplicate", "empty", "digest", "stale", "no-revision"])
def test_ac3_reject_incomplete_or_different_observations(case):
    with pytest.raises(SystemExit) as failure:
        verify(case)
    assert failure.value.code != 0


@pytest.mark.parametrize("case", ["valid", "lightweight", "absent", "hash", "text", "input", "changed", "tag", "error",
                                  "sbom-content", "sbom-coverage"])
def test_ac4_gate_checks_documents_pending_set_and_peeled_tags(case):
    with pytest.raises((SystemExit, subprocess.CalledProcessError)) as outcome:
        verify(case)
    passed = isinstance(outcome.value, SystemExit) and outcome.value.code == 0
    assert passed == (case in {"valid", "lightweight", "absent"})


def test_regression_cab_3022_ac4_retry_merge_after_main_advances():
    # Retry A after B lands. The missing tag must still be created at A.
    assert verify("advanced", "preflight")[0]["create"] == "true"
    assert verify("advanced", "created")[0]["stoa-go--tag_name"] == TAG


@pytest.mark.parametrize("case", ["other-merge", "lightweight", "partial"])
def test_regression_cab_3022_create_only_qualified_missing_drafts(case):
    preflight, _ = verify(case, "preflight")
    assert preflight["create"] == "true"
    name = "portal" if case == "partial" else "stoa-go"
    tag = f"{name}-v{VERSION}"
    calls = []

    def api(cmd, input, **kwargs):
        assert cmd[:2] == ["gh", "api"] and cmd[3:] == ["--method", "POST", "--input", "-"]
        assert "RELEASE_SIGNING_KEY" not in os.environ
        calls.append((cmd[2], json.loads(input)))
        return json.dumps({"id": 11, "draft": True, "tag_name": tag, "target_commitish": R})

    changelog = f"# Changelog\n\n## [{VERSION}](compare)\n\nNew notes\n\n## [1.2.2](old)\nOld notes"
    with patch("subprocess.check_output", api), patch.object(Path, "read_text", return_value=changelog), \
            patch("subprocess.run") as run:
        outputs = execute("release-please", "release", PLAN=preflight["plan"], RELEASE_SIGNING_KEY="key")
    action = "verify" if case == "lightweight" else "sign"
    env = run.call_args.kwargs["env"]
    run.assert_called_once_with([sys.executable, "-B", "scripts/ci/release_tag.py", action, tag, R], check=True, env=env)
    # Only the signing process receives the key.
    assert env.get("RELEASE_SIGNING_KEY") == ("key" if action == "sign" else None)
    assert len(calls) == 1
    assert calls[0] == ("repos/example/repo/releases", {
        "tag_name": tag, "target_commitish": R, "draft": True, "name": tag, "body": "New notes",
    })
    assert outputs == {name + "--" + k: v for k, v in {
        "release_created": "true", "version": VERSION, "tag_name": tag, "id": "11", "draft": "true",
    }.items()}


@pytest.mark.parametrize("notes", ["", "## [1.2.2]\nOld notes", "## [1.2.3]\n\n## [1.2.2]\nOld notes"])
def test_ac4_no_tag_without_matching_notes(notes):
    preflight, _ = verify("other-merge", "preflight")
    with patch("subprocess.check_output") as api, patch("subprocess.run") as run, \
            patch.object(Path, "read_text", return_value=notes):
        with pytest.raises(SystemExit, match="Missing release notes"):
            execute("release-please", "release", PLAN=preflight["plan"])
        api.assert_not_called()
        run.assert_not_called()


@pytest.mark.parametrize("case", ["other-merge", "lightweight"])
def test_regression_no_draft_without_a_signed_tag(case):
    preflight, _ = verify(case, "preflight")
    failure = subprocess.CalledProcessError(1, "release_tag.py")
    with patch("subprocess.check_output") as api, patch("subprocess.run", side_effect=failure), \
            patch.object(Path, "read_text", return_value=f"## [{VERSION}]\nNotes"):
        with pytest.raises(subprocess.CalledProcessError):
            execute("release-please", "release", PLAN=preflight["plan"])
        api.assert_not_called()


def test_regression_every_release_tag_signature_is_verified_before_evidence():
    steps = JOBS["release-please"]["steps"]
    signatures = step("release-please", "signatures")
    assert steps.index(step("release-please", "release")) < steps.index(signatures)
    assert steps.index(signatures) < steps.index(step("release-please", "verified"))
    assert "if" not in signatures
    assert signatures["env"]["TAGS"] == "${{ needs.release-gate.outputs.tags }}"
    assert JOBS["release-gate"]["outputs"]["tags"] == "${{ needs.resolve-candidate.outputs.tags }}"
    assert "id-token" not in JOBS["release-please"]["permissions"]
    assert "/git/refs" not in (WORKFLOWS / "release-please.yml").read_text()
    for tags, expected in ((json.dumps([TAG, "portal-v1.2.3"]), 0), ("[]", 1), ("", 1)):
        mock = 'python3() { [[ "$2 $3" == "scripts/ci/release_tag.py verify" && "$5" == "$GITHUB_SHA" ]]; echo "$4"; }\n'
        result = subprocess.run(["bash", "-eo", "pipefail", "-c", mock + signatures["run"]], text=True,
                                env={"PATH": os.environ["PATH"], "TAGS": tags, "GITHUB_SHA": R}, capture_output=True)
        assert (result.returncode != 0) == bool(expected), result.stderr
        if not expected:
            assert result.stdout.split() == json.loads(tags)


@pytest.mark.parametrize("change", [{"draft": False}, {"target_commitish": "b" * 40},
                                    {"tag_name": "portal-v1.2.3"}, {"id": None}])
def test_ac4_reject_unexpected_creation_response(change):
    preflight, _ = verify("lightweight", "preflight")
    reply = {"draft": True, "target_commitish": R, "tag_name": TAG, "id": 11, **change}
    with patch("subprocess.check_output", return_value=json.dumps(reply)), patch("subprocess.run"), \
            patch.object(Path, "read_text", return_value=f"## [{VERSION}]\nNotes"):
        with pytest.raises(SystemExit, match="Unexpected draft"):
            execute("release-please", "release", PLAN=preflight["plan"])


def test_replay_creates_and_verifies_both_drafts_at_the_tested_sha():
    with pytest.raises(SystemExit) as gate:
        verify("multiple")
    assert gate.value.code == 0
    plan = verify("multiple", "preflight")[0]["plan"]
    tags = {TAG: 10, "portal-v" + VERSION: 11}
    refs, drafts = [], []

    def api(cmd, input, **kwargs):
        payload = json.loads(input)
        assert cmd[2].endswith("/releases") and payload["target_commitish"] == R and payload["draft"] is True
        drafts.append(payload["tag_name"])
        return json.dumps(dict(payload, id=tags[payload["tag_name"]]))

    def sign(cmd, check, env):
        assert check and cmd[2:4] == ["scripts/ci/release_tag.py", "sign"] and cmd[5] == R
        refs.append("refs/tags/" + cmd[4])

    with patch("subprocess.check_output", api), patch("subprocess.run", sign), \
            patch.object(Path, "read_text", return_value=f"## [{VERSION}]\nNotes"):
        created = execute("release-please", "release", PLAN=plan)
    assert sorted(refs) == sorted("refs/tags/" + tag for tag in tags)
    assert sorted(drafts) == sorted(tags)
    verified, uploads = verify("multiple", "created", created)
    assert verified["stoa-go--tag_name"] == TAG and verified["portal--tag_name"] == "portal-v" + VERSION
    portal = "portal-v" + VERSION
    assert sorted(uploads) == sorted(["release-candidate.json", "release-candidate.txt"] * 2 + [
        TAG + ".source.spdx.json",
        *(f"{portal}.{kind}.spdx.json" for kind in ("source", "image-amd64", "image-arm64", "image-index")),
    ])


def test_regression_cab_3022_only_verified_pulls_are_marked():
    steps = JOBS["release-please"]["steps"]
    mark = step("release-please", "mark")
    assert steps.index(mark) > steps.index(step("release-please", "verified"))
    assert "if" not in mark
    assert mark["env"] == {"GH_TOKEN": "${{ secrets.RELEASE_PLEASE_TOKEN }}",
                           "PULLS": "${{ steps.resolve.outputs.pulls }}"}
    with patch("subprocess.run") as edit:
        execute("release-please", "mark", PULLS="[4149, 4150]")
        assert edit.call_count == 2
        for number in ("4149", "4150"):
            edit.assert_any_call(["gh", "pr", "edit", number, "--repo", "example/repo",
                                  "--add-label", "autorelease: tagged", "--remove-label",
                                  "autorelease: pending"], check=True)


@pytest.mark.parametrize("case,reason", [
    ("full-rerun", "Only resume drafts on a retry"),
    ("diverged", "Qualified commit"),
    ("config-drift", "Release configuration and versions"),
    ("version-drift", "Release configuration and versions"),
    ("fetch-error", "Fetch current main"),
    ("changed", "Pending and recovered drafts"),
    ("tag", f"{TAG} targets {R}"),
])
def test_ac4_retry_rejects_unverified_main_or_candidate_drift(case, reason):
    with pytest.raises(SystemExit, match=reason):
        verify(case, "preflight")


@pytest.mark.parametrize("misses", [0, 2])
def test_created_draft_listing_stops_at_exact_coverage(misses):
    draft = {"tag_name": TAG, "id": 10, "draft": True, "target_commitish": R}
    portal = dict(draft, tag_name="portal-v" + VERSION, id=11)
    listing = Mock(side_effect=[json.dumps([[draft]])] * misses + [json.dumps([[draft], [portal]])])
    with patch("time.sleep") as sleep:
        out, _ = verify("partial", "created", listing=listing)
    assert out["stoa-go--id"] == "10" and out["portal--id"] == "11"
    assert listing.call_count == misses + 1
    assert sleep.call_args_list == [call(2)] * misses


def test_created_draft_listing_exhausts_five_attempts():
    listing = Mock(return_value="[[]]")
    with patch("time.sleep") as sleep, pytest.raises(SystemExit, match="Exact draft coverage"):
        verify(phase="created", listing=listing)
    assert listing.call_count == 5
    assert sleep.call_args_list == [call(2), call(2), call(4), call(4)]


@pytest.mark.parametrize("change", [{"draft": False}, {"target_commitish": "b" * 40}, {"id": True}, None],
                         ids=["published", "wrong-target", "invalid-id", "duplicate"])
def test_created_draft_listing_rejects_incompatible_drafts_immediately(change):
    draft = {"tag_name": TAG, "id": 10, "draft": True, "target_commitish": R}
    pages = [[dict(draft, **change)]] if change else [[draft], [dict(draft, id=11)]]
    listing = Mock(return_value=json.dumps(pages))
    with patch("time.sleep") as sleep, pytest.raises(SystemExit, match=f"Compatible draft {TAG}"):
        verify("partial", "created", listing=listing)
    listing.assert_called_once()
    sleep.assert_not_called()


def test_preflight_reads_incomplete_draft_listing_once():
    listing = Mock(return_value="[[]]")
    with patch("time.sleep") as sleep:
        assert verify(phase="preflight", listing=listing)[0]["create"] == "true"
    listing.assert_called_once()
    sleep.assert_not_called()


def test_ac4_release_retry_and_asset_identity():
    assert verify("absent", "preflight")[0]["create"] == "true"
    assert verify("resume", "preflight")[0]["create"] == "false"
    for case in ("published", "asset"):
        with pytest.raises(SystemExit):
            verify(case, "preflight")
    for case in ("wrong-output", "extra-output", "absent"):
        with pytest.raises(SystemExit):
            verify(case, "created")
    out, uploads = verify("valid", "created")
    assert out["stoa-go--tag_name"] == TAG
    # SBOMs go first: image promotion refuses a release without the candidate documents.
    assert uploads == [TAG + ".source.spdx.json", "release-candidate.json", "release-candidate.txt"]
    assert verify("no-attached-sbom", "created") == (out, [TAG + ".source.spdx.json"])
    assert verify("resume", "created") == (out, [])
    assert verify("partial", "preflight")[0]["create"] == "true"
    combined, attached = verify("partial", "created")
    assert combined["portal--id"] == "11" and combined["stoa-go--id"] == "10"
    assert attached[-2:] == uploads[-2:] and len(attached) == 6
    assert all(name.startswith("portal-v" + VERSION) for name in attached[:-2])


def test_ac5_aggregate_created_and_recovered_releases():
    script = step("release-please", "aggregate")["run"].replace('>> "$GITHUB_OUTPUT"', ">&1")
    outputs, _ = verify("partial", "created")
    for values, expected in ((outputs, "portal,stoa-go"), ({}, "")):
        rendered = re.sub(r"\$\{\{ steps\.verified\.outputs\['([^']+)'\] \}\}",
                          lambda m, values=values: values.get(m[1], ""), script)
        result = subprocess.check_output(["bash", "-ec", rendered], env={}, text=True)
        assert f"any_release={str(bool(expected)).lower()}\nservices={expected}\n" in result


def test_ac5_downstream_requires_publication():
    outputs = JOBS["release-please"]["outputs"]
    for prefix in ("api", "ui", "portal", "gateway", "stoa_go"):
        for field in ("release_created", "version", "tag_name"):
            assert f"{prefix}_{field}" in outputs
    go = JOBS["trigger-goreleaser"]
    docs = JOBS["trigger-docs-changelog-sync"]
    assert go["needs"] == docs["needs"] == "release-please"
    assert go["if"] == "${{ needs.release-please.outputs.stoa_go_release_published == 'true' }}"
    assert docs["if"] == "${{ needs.release-please.outputs.any_release_published == 'true' }}"
    assert go["with"] == {"tag": "${{ needs.release-please.outputs.stoa_go_tag_name }}",
                          "version": "${{ needs.release-please.outputs.stoa_go_version }}"}
    assert "needs.release-please.outputs.published_services" in docs["steps"][0]["run"]


@pytest.mark.parametrize("draft,release_id,reply,expected", [
    ("true", "", "false", ""), ("false", "", "true", "stoa-go"),
    ("", "12", "false", "stoa-go"), ("", "12", "true", ""),
    ("", "bad", "false", None), ("", "12", "unknown", None), ("", "12", "error", None),
])
def test_ac5_drafts_and_id_fallback(draft, release_id, reply, expected):
    state = step("release-please", "release_state")
    env = dict.fromkeys(state["env"], "")
    env.update(GITHUB_REPOSITORY="example/repo", API_CREATED="true",
               API_DRAFT="true", STOA_GO_CREATED="true", STOA_GO_TAG=TAG, STOA_GO_ID=release_id,
               STOA_GO_DRAFT=draft, REPLY=reply)
    mock = """
    gh() {
      [[ "$2" == repos/example/repo/releases/12 && "$REPLY" != error ]] || return 1
      echo "$REPLY"
    }
    """
    script = state["run"].replace('>> "$GITHUB_OUTPUT"', ">&1")
    result = subprocess.run(["bash", "-ec", mock + script], env=env, text=True, capture_output=True)
    if expected is None:
        assert result.returncode
    else:
        assert result.returncode == 0, result.stderr
        assert f"published_services={expected}\n" in result.stdout
        for key in ("stoa_go_release_published", "any_release_published"):
            assert f"{key}={str(bool(expected)).lower()}\n" in result.stdout
