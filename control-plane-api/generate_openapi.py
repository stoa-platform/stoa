# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Run python -I generate_openapi.py to refresh the public contract."""

import argparse
import json
import os
import sys
import tempfile
from contextlib import chdir
from pathlib import Path

if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=root / "openapi-snapshot.json")
    output = parser.parse_args().output.resolve()
    os.environ.clear()
    os.environ.update(
        VERSION="2.0.0",  # Public contract version, independent of package releases.
        CHAT_ENABLED="true",
        DOCS_SEARCH_ENABLED="true",
        STOA_ENABLE_KAFKA_CONSUMERS="false",
    )
    os.environ["GITHUB_TOKEN"] = "unused-offline-placeholder"
    sys.path.insert(0, str(root))
    # Both settings classes look for .env relative to the working directory.
    with tempfile.TemporaryDirectory() as cwd, chdir(cwd):
        from src.main import app

        output.write_text(json.dumps(app.openapi(), indent=2, sort_keys=True), encoding="utf-8")
