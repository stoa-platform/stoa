# SPDX-License-Identifier: Apache-2.0
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

script = Path(__file__).with_name("check_image_pinning.py")
if not script.exists():
    script = Path(__file__).parents[1] / "check_image_pinning.py"
spec = importlib.util.spec_from_file_location("guard", script)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
D = "sha256:" + "a" * 64


class PinningTests(unittest.TestCase):
    def test_dockerfile_syntax_requires_literal_digest(self):
        frontend = "docker/dockerfile:1"
        for value in (frontend, frontend + "@sha256:abc", frontend + "@sha256:" + "g" * 64,
                      frontend + "@${DIGEST}", frontend + " # pinned@" + D, ""):
            with self.subTest(value=value):
                self.assertEqual(guard.findings("Dockerfile.agent", "# syntax=" + value),
                                 [(1, "syntax-unpinned")])
        self.assertFalse(guard.findings("Dockerfile", "# syntax=" + frontend + "@" + D + "\nFROM scratch"))
        self.assertEqual(guard.findings("Dockerfile", "\ufeff#syntax=" + frontend), [(1, "syntax-unpinned")])
        self.assertFalse(guard.findings("Dockerfile", "FROM scratch"))

    def test_dockerfile_syntax_context(self):
        directive = "  #SyNtAx = docker/dockerfile:1"
        self.assertEqual(guard.findings("build.Dockerfile", directive), [(1, "syntax-unpinned")])
        self.assertEqual(guard.findings("guide.md", "```dockerfile\n" + directive + "\n```"),
                         [(2, "syntax-unpinned")])
        for path in ("example.py", "config.yaml", "guide.md"):
            self.assertFalse(guard.findings(path, directive))

    def test_copy_from_external_image(self):
        for prefix in ("COPY --from=", "  cOpY --link --chown=1000:1000 --platform=linux/amd64 --FROM=",
                       'COPY --exclude="some file" \\\n  --from='):
            for value, kind in (
                ("tools", "image-unpinned"),
                ("registry.example/tools:1", "image-unpinned"),
                ("tools@sha256:abc", "image-unpinned"),
                ("${IMAGE}", "image-interpolation"),
                ("{{ image }}", "image-interpolation"),
                ("$IMAGE@" + D, "image-interpolation"),
            ):
                with self.subTest(prefix=prefix, value=value):
                    self.assertEqual(guard.findings("Dockerfile", prefix + value + " /bin/tool /bin/"),
                                     [(1, kind)])
            self.assertFalse(guard.findings("Dockerfile", prefix + "registry.example/tools:1@" + D + " /tool /"))

    def test_copy_from_stage(self):
        base = "from --platform=$BUILDPLATFORM scratch as Runtime-Libs\nFROM scratch\n"
        for stage in ("runtime-libs", "0", "scratch"):
            with self.subTest(stage=stage):
                self.assertFalse(guard.findings("Dockerfile", base + "COPY --from=" + stage + " /lib /"))
        self.assertEqual(guard.findings("Dockerfile", base + "COPY --from=runtime /lib /\nFROM scratch AS runtime"),
                         [(3, "image-unpinned")])

    def test_copy_from_only_in_instruction_flags(self):
        for line in ("  # COPY --from=tools:1 /bin/tool /", "COPY file --from=tools:1 /",
                     "RUN echo COPY --from=tools:1", "ADD https://example.org/file /"):
            self.assertFalse(guard.findings("Dockerfile", line))

    def test_consumers(self):
        for prefix in ("image: ", "FROM ", "docker" + " run --rm -p example:80 ", "kubectl run app --" + "image="):
            for value in ("nginx", "nginx:latest", "nginx:alpine", "nginx:8.13.4", "ghcr.io/team/app:" + "dev-latest", "${IMAGE}", "${IMAGE:-nginx:latest}", "nginx@sha256:${DIGEST}"):
                with self.subTest(prefix=prefix, value=value):
                    self.assertTrue(guard.findings("Dockerfile" if prefix == "FROM " else "guide.md", prefix + value))
            self.assertFalse(guard.findings("Dockerfile" if prefix == "FROM " else "guide.md", prefix + "nginx@" + D))
        self.assertFalse(guard.findings("Dockerfile", "from nginx@" + D + " as builder\nFROM builder AS final"))
        self.assertTrue(guard.findings("config.json", '{' + '"image": "nginx:1.2.3"}'))
        self.assertTrue(guard.findings("config.json", '{\n  ' + '"image": "nginx:latest"\n}'))
        self.assertTrue(guard.findings("config.yml", '{name: app, ' + 'image: nginx:latest, imagePull' + 'Policy: Always}'))
        self.assertFalse(guard.findings("config.yml", "spec: {restartPolicy: Always}"))
        self.assertFalse(guard.findings("config.yml", "image: ghcr.io/team/app:" + "latest@" + D))

    def test_helm_policy_docs(self):
        self.assertTrue(guard.findings("values.yaml", "image:\n  repository: nginx\n  tag: '1.2.3'"))
        self.assertFalse(guard.findings("values.yaml", "image:\n  repository: nginx\n  tag: '1.2.3'\n  digest: " + D + " # pinned"))
        self.assertTrue(guard.findings("values.yaml", "image:\n  repository: nginx"))
        self.assertTrue(guard.findings("test.yaml", "pullPolicy: 'Always'"))
        self.assertFalse(guard.findings("test.yaml", "imagePullPolicy: IfNotPresent"))
        self.assertTrue(guard.findings("docs/guide.md", "Use `ghcr.io/team/app:1.2.3`."))
        self.assertFalse(guard.findings("docs/guide.md", "Use `http:`, `CAB-2343:42`, `path:line`."))
        self.assertTrue(guard.findings("docs/guide.md", "```yaml\nimage: nginx:1.2.3\n```"))

    def test_metadata(self):
        base = "- uses: docker/metadata-action@" + "a" * 40 + "\n  with:\n    tags: |\n      "
        for tag in ("type=semver,pattern={{version}}", "type=match,pattern=v(.*)"):
            self.assertTrue(guard.findings("build.yml", base + tag))
            self.assertFalse(guard.findings("build.yml", base + tag + "\n    flavor: |\n      latest=false"))
            self.assertTrue(guard.findings("build.yml", base + tag + "\n- uses: other/action@x\n  with:\n    flavor: latest=false"))
            self.assertTrue(guard.findings("build.yml", base + tag + "\n    flavor: |\n      latest=false\n      latest=auto"))
        for tag in ("type=raw,value=${{ inputs.environment }}-latest", "type=raw,enable=true,value=latest"):
            self.assertTrue(guard.findings("build.yml", base + tag))
        self.assertFalse(guard.findings("build.yml", base + "type=raw,value=${{ inputs.environment }}-${{ github.sha }}"))

    def test_direct_interpolated_publications(self):
        for image in ("ghcr.io/team/app", "${{ env.IMAGE }}"):
            source = "tags: |\n  " + image + ":${{ inputs.environment }}-latest"
            self.assertEqual(guard.findings("build.yml", source), [(2, "publication-floating")])
            self.assertFalse(guard.findings("build.yml", source + "@" + D))
        source = "- uses: 'docker/metadata-action@" + "a" * 40 + "'\n  with:\n    tags: |\n      type=semver,pattern={{version}}"
        self.assertEqual(guard.findings("build.yml", source), [(4, "metadata-implicit-latest")])

    def test_regression_publication_regex_is_linear(self):
        # CodeQL py/redos (alert 1523): "-/" followed by many "$/" backtracked exponentially.
        import time

        start = time.monotonic()
        self.assertEqual(guard.findings("build.yml", "-/" + "$/" * 28 + "!"), [])
        self.assertLess(time.monotonic() - start, 1.0)

    def test_file_citations_and_sql(self):
        for value in ("module.py:123", "src/module.rs:42-50", "path/file.ext:123", "Dockerfile:12"):
            self.assertFalse(guard.findings("docs/guide.md", "See `" + value + "`."))
        for value in ("nginx:1", "alpine:3.20", "nginx:alpine", "ghcr.io/team/app.py:1", "registry/app.py:1"):
            self.assertTrue(guard.findings("docs/guide.md", "Use `" + value + "`."))
        for path in ("module.py", "module.go", "docs/guide.md"):
            self.assertFalse(guard.findings(path, 'query = """SELECT name\nFROM entries\nWHERE active = true"""'))
        self.assertFalse(guard.findings("docs/guide.md", "```sql\nSELECT name\nFROM entries\n```"))

    def test_explicit_dockerfile_contexts(self):
        for path in ("Dockerfile", "service/Dockerfile.dev", "templates/Dockerfile.j2", "service/build.Dockerfile", "templates/build.Dockerfile.tpl"):
            self.assertTrue(guard.allowed(path))
            for image in ("nginx", "nginx:1", "alpine:3.20", "${IMAGE}"):
                self.assertTrue(guard.findings(path, "FROM " + image))
            self.assertFalse(guard.findings(path, "FROM nginx@" + D + " AS base\nFROM base"))
        for fence in ("```dockerfile", "~~~Dockerfile", "```docker"):
            close = fence[:3]
            self.assertTrue(guard.findings("docs/guide.md", fence + "\nFROM nginx:1\n" + close))
            self.assertFalse(guard.findings("docs/guide.md", fence + "\nFROM nginx@" + D + "\n" + close))
        source = "```dockerfile\nFROM nginx@" + D + " AS builder\n```\n```dockerfile\nFROM builder\n```"
        self.assertEqual(guard.findings("docs/guide.md", source), [(5, "image-unpinned")])

    def test_paths(self):
        for path in ("private/x.yml", "a/prive/x", "codex-9.log", "a/codex.log", "claude.log", "ACCES.md", "candidate.env", "notes.txt"):
            self.assertFalse(guard.allowed(path))
        for path in ("tests/image_fixture.yaml", "docs/guide.md", "Dockerfile", "service/Dockerfile.dev"):
            self.assertTrue(guard.allowed(path))

    def test_git_boundary_and_touched_debt(self):
        with tempfile.TemporaryDirectory() as root:
            def git(*args):
                return subprocess.check_output(["git", "-C", root, *args], stderr=subprocess.DEVNULL).decode().strip()
            git("init", "-q")
            guide = Path(root) / "guide.md"
            guide.write_text("image" + ": nginx:1.2.3\n")
            def commit():
                git("add", ".")
                git("-c", "user.name=Guard", "-c", "user.email=guard@example.invalid", "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
                return git("rev-parse", "HEAD")
            base = commit()
            guide.write_text(guide.read_text() + "# changed\n")
            head = commit()
            def run(start):
                return subprocess.run(["python3", "-B", str(script.resolve()), "--base", start, "--head", head], cwd=root, capture_output=True, text=True)
            result = run(base)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "guide.md:1:image-unpinned\n", ""))
            result = run("0" * 40)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (1, guard.GUARD + ":1:scan-failed\n", ""))



class CommitRangeTests(unittest.TestCase):
    """The range covers what the head changed since it left the base branch."""

    UNPINNED = "image" + ": nginx:1.2.3\n"

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.git("init", "-q")
        self.write("debt.yaml", self.UNPINNED)
        self.write("README.md", "fixture\n")
        self.fork = self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args], stderr=subprocess.DEVNULL).decode().strip()

    def write(self, name, text):
        (self.root / name).write_text(text)

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "user.name=Guard", "-c", "user.email=guard@example.invalid", "-c", "commit.gpgsign=false",
                 "commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def advance_base(self):
        """Pin the old debt and add new debt on the base branch only."""
        self.write("debt.yaml", "image: nginx@" + D + "\n")
        self.write("base-only.yaml", self.UNPINNED)
        base = self.commit()
        self.git("checkout", "-q", "--detach", self.fork)
        return base

    def scan(self, base, head):
        result = subprocess.run(["python3", "-B", str(script.resolve()), "--base", base, "--head", head],
                                cwd=self.root, capture_output=True, text=True)
        return result.returncode, result.stdout, result.stderr

    def test_regression_stale_head_ignores_files_changed_only_on_base(self):
        base = self.advance_base()
        self.write("README.md", "changed by the pull request\n")
        self.assertEqual(self.scan(base, self.commit()), (0, "", ""))

    def test_stale_head_still_reports_its_own_files(self):
        base = self.advance_base()
        cases = {
            "added": lambda: self.write("new.yaml", self.UNPINNED),
            "modified": lambda: self.write("debt.yaml", self.UNPINNED + "# changed\n"),
            "renamed": lambda: self.git("mv", "debt.yaml", "renamed.yaml"),
        }
        paths = {"added": "new.yaml", "modified": "debt.yaml", "renamed": "renamed.yaml"}
        for name, change in cases.items():
            with self.subTest(change=name):
                self.git("checkout", "-q", "--detach", self.fork)
                change()
                self.assertEqual(self.scan(base, self.commit()), (1, paths[name] + ":1:image-unpinned\n", ""))

    def test_unrelated_histories_fail_closed(self):
        self.git("checkout", "-q", "--orphan", "unrelated")
        self.git("rm", "-rqf", ".")
        self.write("README.md", "unrelated\n")
        self.assertEqual(self.scan(self.fork, self.commit()), (1, guard.GUARD + ":1:scan-failed\n", ""))


if __name__ == "__main__":
    unittest.main()
