# regression for CAB-3257
"""Regression tests for CAB-3257: BENCH_API_URL override in run-api-bench.sh."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "run-api-bench.sh"


def _run_bench(
    tmp_path: Path,
    extra_args: list[str] | None = None,
    bench_api_url: str | None = None,
) -> list[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    args_file = tmp_path / "locust_args.txt"
    output_dir = tmp_path / "output"

    fake_locust = bin_dir / "locust"
    fake_locust.write_text(
        '#!/usr/bin/env bash\nprintf \'%s\\n\' "$@" > "${FAKE_LOCUST_ARGS_FILE}"\nexit 0\n',
        encoding="utf-8",
    )
    fake_locust.chmod(0o755)

    env = os.environ.copy()
    env.pop("BENCH_API_URL", None)
    env.pop("KEYCLOAK_URL", None)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["FAKE_LOCUST_ARGS_FILE"] = str(args_file)
    if bench_api_url is not None:
        env["BENCH_API_URL"] = bench_api_url

    cmd = ["bash", str(SCRIPT_PATH), "--output", str(output_dir)]
    if extra_args:
        cmd.extend(extra_args)

    result = subprocess.run(
        cmd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
    assert args_file.exists(), "fake locust was not invoked"
    return args_file.read_text(encoding="utf-8").splitlines()


def _extract_host_arg(locust_args: list[str]) -> str:
    assert "--host" in locust_args, f"--host not found in {locust_args}"
    idx = locust_args.index("--host")
    return locust_args[idx + 1]


def test_regression_cab_3257_bench_api_url_overrides_host(tmp_path: Path) -> None:
    args = _run_bench(
        tmp_path,
        extra_args=["--host", "http://cli-host:8000"],
        bench_api_url="http://override:9",
    )
    assert _extract_host_arg(args) == "http://override:9"


def test_regression_cab_3257_bench_api_url_overrides_default(tmp_path: Path) -> None:
    args = _run_bench(tmp_path, bench_api_url="http://override:9")
    assert _extract_host_arg(args) == "http://override:9"


def test_regression_cab_3257_default_host_without_bench_api_url(tmp_path: Path) -> None:
    args = _run_bench(tmp_path)
    assert _extract_host_arg(args) == "http://localhost:8000"


def test_regression_cab_3257_cli_host_used_when_bench_api_url_unset(
    tmp_path: Path,
) -> None:
    args = _run_bench(tmp_path, extra_args=["--host", "http://custom-host:9090"])
    assert _extract_host_arg(args) == "http://custom-host:9090"
