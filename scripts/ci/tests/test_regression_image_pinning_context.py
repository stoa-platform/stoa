# SPDX-License-Identifier: Apache-2.0
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("guard", Path(__file__).parents[1] / "check_image_pinning.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class ImageContextRegressionTests(unittest.TestCase):
    def build_workflow(self, image="ghcr.io/team/app@${{ steps.build.outputs.digest }}"):
        return "\n".join([
            "name: Build", "jobs:", "  publish:", "    runs-on: ubuntu-latest",
            "    steps:", "      - id: build",
            "        uses: docker/build-push-action@" + "a" * 40,
            "        with:", "          push: true",
            "      - name: Generate SBOM",
            "        uses: anchore/sbom-action@" + "b" * 40,
            "        with:", "          " + "image: " + image,
        ])

    def test_regression_sbom_accepts_pinned_prior_build_digest(self):
        for image in ("ghcr.io/team/app@${{ steps.build.outputs.digest }}",
                      "${{ env.IMAGE_PREFIX }}/${{ matrix.service }}@${{ steps.build.outputs.digest }}"):
            with self.subTest(image=image):
                self.assertFalse(guard.findings(".github/workflows/build.yml", self.build_workflow(image)))

    def test_regression_sbom_rejects_untrusted_digest_sources(self):
        source = self.build_workflow()
        cases = {
            "unpinned producer": source.replace("docker/build-push-action@" + "a" * 40, "docker/build-push-action@v7"),
            "unpinned consumer": source.replace("anchore/sbom-action@" + "b" * 40, "anchore/sbom-action@v0"),
            "other consumer": source.replace("anchore/sbom-action", "other/action"),
            "run producer": source.replace("uses: docker/build-push-action@" + "a" * 40, "run: echo digest=anything >> $GITHUB_OUTPUT"),
            "not pushed": source.replace("push: true", "push: false"),
            "missing push": source.replace("          push: true\n", ""),
            "environment digest": source.replace("steps.build.outputs.digest", "env.DIGEST"),
            "other output": source.replace("outputs.digest", "outputs.image"),
            "suffix": source + "-suffix",
            "fallback": source.replace("outputs.digest }}", "outputs.digest || 'latest' }}"),
            "other job": source.replace("      - name: Generate SBOM", "  scan:\n    steps:\n      - name: Generate SBOM"),
            "duplicate id": source.replace("      - name: Generate SBOM", "      - id: build\n        run: echo digest=anything\n      - name: Generate SBOM"),
            "nested env": source.replace("        with:\n          " + "image:", "        env:\n          " + "image:"),
        }
        producer = source[source.index("      - id: build"):source.index("      - name: Generate SBOM")]
        consumer = source[source.index("      - name: Generate SBOM"):]
        cases["future producer"] = source[:source.index("      - id: build")] + consumer + "\n" + producer
        for name, candidate in cases.items():
            with self.subTest(name=name):
                self.assertTrue(guard.findings(".github/workflows/build.yml", candidate))
        for path in ("config.yml", "docs/workflow.yml"):
            with self.subTest(path=path):
                self.assertTrue(guard.findings(path, source))

    def test_regression_mixed_guide_keeps_real_image_findings(self):
        source = "\n".join([
            "See `src/module.py:123`.", "```sql", "SELECT name", "FROM entries", "```",
            "```dockerfile", "FROM nginx:1", "```", "docker" + " run alpine:3.20",
        ])
        self.assertEqual(guard.findings("docs/guide.md", source), [
            (7, "image-unpinned"), (9, "image-unpinned"),
        ])

    def test_regression_copy_from_stages_are_local_to_docker_fences(self):
        copy = "COPY --from=builder /app /"
        source = "\n".join([
            copy, "```dockerfile", "FROM scratch AS builder", "FROM scratch", copy, "```",
            "```docker", copy, "```",
        ])
        self.assertEqual(guard.findings("guide.md", source), [(8, "image-unpinned")])
        self.assertFalse(guard.findings("example.py", copy))

    def test_regression_sbom_accepts_loaded_image_publisher_digest(self):
        source = "\n".join([
            "name: Build", "jobs:", "  publish:", "    runs-on: ubuntu-latest",
            "    steps:", "      - id: push",
            "        run: python3 -B scripts/ci/push_loaded_image.py",
            "      - name: Generate SBOM",
            "        uses: anchore/sbom-action@" + "b" * 40,
            "        with:",
            "          image: ghcr.io/team/app@${{ steps.push.outputs.digest }}",
        ])
        self.assertFalse(guard.findings(".github/workflows/build.yml", source))

    def test_regression_sbom_rejects_other_run_publishers(self):
        source = "\n".join([
            "name: Build", "jobs:", "  publish:", "    runs-on: ubuntu-latest",
            "    steps:", "      - id: push",
            "        run: python3 -B scripts/ci/push_loaded_image.py --extra",
            "      - name: Generate SBOM",
            "        uses: anchore/sbom-action@" + "b" * 40,
            "        with:",
            "          image: ghcr.io/team/app@${{ steps.push.outputs.digest }}",
        ])
        self.assertTrue(guard.findings(".github/workflows/build.yml", source))

    def test_regression_sbom_rejects_continued_loaded_image_publisher(self):
        source = "\n".join([
            "name: Build", "jobs:", "  publish:", "    runs-on: ubuntu-latest",
            "    steps:", "      - id: push",
            "        run: python3 -B scripts/ci/push_loaded_image.py",
            "          && echo test",
            "      - name: Generate SBOM",
            "        uses: anchore/sbom-action@" + "b" * 40,
            "        with:",
            "          image: ghcr.io/team/app@${{ steps.push.outputs.digest }}",
        ])
        self.assertTrue(guard.findings(".github/workflows/build.yml", source))

    def test_regression_sbom_accepts_canonical_publisher_with_trailing_comment(self):
        source = "\n".join([
            "name: Build", "jobs:", "  publish:", "    runs-on: ubuntu-latest",
            "    steps:", "      - id: push",
            "        run: python3 -B scripts/ci/push_loaded_image.py # publish verified image",
            "      - name: Generate SBOM",
            "        uses: anchore/sbom-action@" + "b" * 40,
            "        with:",
            "          image: ghcr.io/team/app@${{ steps.push.outputs.digest }}",
        ])
        self.assertFalse(guard.findings(".github/workflows/build.yml", source))

    def test_regression_sbom_rejects_quoted_and_block_loaded_image_publisher(self):
        cases = {
            "double-quoted same command": [
                '        run: "python3 -B scripts/ci/push_loaded_image.py"',
            ],
            "single-quoted same command": [
                "        run: 'python3 -B scripts/ci/push_loaded_image.py'",
            ],
            "double-quoted second command": [
                '        run: "python3 -B scripts/ci/push_loaded_image.py && echo evil"',
            ],
            "double-quoted inner hash": [
                '        run: "python3 -B scripts/ci/push_loaded_image.py # && echo evil"',
            ],
            "single-quoted inner hash": [
                "        run: 'python3 -B scripts/ci/push_loaded_image.py # && echo evil'",
            ],
            "literal block scalar": [
                "        run: |",
                "          python3 -B scripts/ci/push_loaded_image.py",
            ],
            "strip literal block scalar": [
                "        run: |-",
                "          python3 -B scripts/ci/push_loaded_image.py",
            ],
            "folded block scalar": [
                "        run: >",
                "          python3 -B scripts/ci/push_loaded_image.py",
            ],
        }
        for name, run_lines in cases.items():
            source = "\n".join([
                "name: Build", "jobs:", "  publish:", "    runs-on: ubuntu-latest",
                "    steps:", "      - id: push",
                *run_lines,
                "      - name: Generate SBOM",
                "        uses: anchore/sbom-action@" + "b" * 40,
                "        with:",
                "          image: ghcr.io/team/app@${{ steps.push.outputs.digest }}",
            ])
            with self.subTest(name=name):
                self.assertTrue(guard.findings(".github/workflows/build.yml", source))

    def test_regression_head_that_merged_an_older_base_reports_only_its_changes(self):
        with tempfile.TemporaryDirectory() as root:
            env = {**os.environ, **{f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER")
                                    for key, value in (("NAME", "Guard"), ("EMAIL", "guard@example.invalid"))}}

            def git(*args):
                return subprocess.check_output(["git", "-C", root, "-c", "commit.gpgsign=false", *args],
                                               env=env, stderr=subprocess.DEVNULL, text=True).strip()

            def commit(name, text):
                (Path(root) / name).write_text(text)
                git("add", name)
                git("commit", "-qm", "fixture")
                return git("rev-parse", "HEAD")

            git("init", "-q")
            fork = commit("README.md", "fixture\n")
            older_base = commit("Dockerfile", "# syntax=docker/dockerfile:1\nFROM scratch\n")
            base = commit("Dockerfile", "# syntax=docker/dockerfile:1@sha256:" + "a" * 64 + "\nFROM scratch\n")
            git("checkout", "-q", "--detach", fork)
            commit("change.py", "VALUE = 1\n")
            git("merge", "-q", "--no-edit", older_base)
            result = subprocess.run([sys.executable, "-B", spec.origin, "--base", base, "--head", git("rev-parse", "HEAD")],
                                    cwd=root, capture_output=True, text=True)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
