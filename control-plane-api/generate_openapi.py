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

ROOT = Path(__file__).resolve().parent
SNAPSHOT = ROOT / "openapi-snapshot.json"
DOWNLOAD = ROOT.parent / "apis/control-plane-api/openapi.json"


def download(contract: dict, output: Path) -> None:
    """Keep the historical docs URL limited to its surviving operations and reachable schemas."""
    paths = {}
    for line in (ROOT / "docs-operations.txt").read_text(encoding="utf-8").splitlines():
        path, *methods = line.split()
        paths[path] = {method: contract["paths"][path][method] for method in methods}

    schemas = {}

    def visit(value):
        if isinstance(value, dict):
            if "$ref" in value:
                name = value["$ref"].removeprefix("#/components/schemas/")
                if name not in schemas:
                    schemas[name] = contract["components"]["schemas"][name]
                    visit(schemas[name])
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(paths)
    components = {**contract["components"], "schemas": schemas}
    used = {tag for item in paths.values() for op in item.values() for tag in op.get("tags", [])}
    tags = [tag for tag in contract.get("tags", []) if tag["name"] in used]
    spec = {**contract, "paths": paths, "components": components, "tags": tags}
    output.write_text(json.dumps(spec, indent=2, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Export only the canonical contract to a temporary file")
    parser.add_argument("--download-only", type=Path, help="Build the docs download from the committed snapshot")
    args = parser.parse_args()
    if args.download_only:
        download(json.loads(SNAPSHOT.read_bytes()), args.download_only)
        sys.exit()
    output = (args.output or SNAPSHOT).resolve()
    # Both settings classes look for .env relative to the working directory.
    with tempfile.TemporaryDirectory() as cwd, chdir(cwd):
        os.environ.clear()
        os.environ.update(
            VERSION="2.0.0",  # Public contract version, independent of package releases.
            # Enable chat and docs search deliberately to publish the complete contract.
            CHAT_ENABLED="true",
            DOCS_SEARCH_ENABLED="true",
            STOA_ENABLE_KAFKA_CONSUMERS="false",
        )
        os.environ["GITHUB_TOKEN"] = "unused-offline-placeholder"
        sys.path.insert(0, str(ROOT))
        from src.main import app

        output.write_text(json.dumps(app.openapi(), indent=2, sort_keys=True), encoding="utf-8")
    if not args.output:
        download(json.loads(SNAPSHOT.read_bytes()), DOWNLOAD)
