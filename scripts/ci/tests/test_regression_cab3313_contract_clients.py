"""Run the contract client checks from the scripts CI suite."""

import subprocess
from pathlib import Path


def test_regression_cab3313_contract_clients() -> None:
    subprocess.run(
        ["bash", "scripts/tests/regression_cab3313_contract_clients.sh"],
        cwd=Path(__file__).resolve().parents[3],
        check=True,
        timeout=30,
    )
