"""Regression tests: stoa-gateway keeps wasmtime on a fixed 48.x release.

wasmtime 48.0.10 and earlier 48.x releases are affected by fourteen RustSec
advisories published on 2026-12-04, including RUSTSEC-2026-0634 (Cranelift
spillslot offsets wrap for very large function frames) and RUSTSEC-2026-0637
(Cranelift jump offsets could overflow at extreme ends of ranges). The twelve
others are RUSTSEC-2026-0633, -0635, -0636, -0638, -0639, -0640, -0641, -0642,
-0643, -0646, -0647 and -0648. On the 48.x line, all fourteen are patched in
`>= 48.0.11, < 49.0.0`; the 49.x line is not patched at all.

The optional `wasmtime` dependency of stoa-gateway (the `wasm` feature) must
therefore require at least 48.0.11, and every `wasmtime` package locked in
stoa-gateway/Cargo.lock must stay within that patched range. Moving to a later
major needs its own patched floor, and an update of these tests.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = "stoa-gateway/Cargo.toml"
LOCKFILE = "stoa-gateway/Cargo.lock"
FIXED = (48, 0, 11)
NEXT_MAJOR = (49, 0, 0)


def _load(path: str) -> dict:
    return tomllib.loads((ROOT / path).read_text())


def _version(text: str) -> tuple[int, int, int] | None:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", text.strip())
    return tuple(int(part) for part in match.groups()) if match else None


def test_regression_wasmtime_manifest_floor_is_patched() -> None:
    dependency = _load(MANIFEST).get("dependencies", {}).get("wasmtime")
    assert dependency is not None, f"{MANIFEST}: [dependencies] must declare wasmtime"
    requirement = dependency if isinstance(dependency, str) else dependency.get("version", "")
    # A bare or caret requirement ("48.0.11", "^48.0.11") or an exact one
    # ("=48.0.11") keeps Cargo within the same 48.x major.
    floor = _version(requirement.removeprefix("^").removeprefix("="))
    assert floor is not None, (
        f"{MANIFEST}: wasmtime requirement {requirement!r} must be a plain x.y.z floor"
    )
    assert floor >= FIXED, (
        f"{MANIFEST}: wasmtime floor {floor} is below {FIXED}; releases before "
        "48.0.11 are affected by RUSTSEC-2026-0634, RUSTSEC-2026-0637 and 12 more"
    )
    assert floor < NEXT_MAJOR, (
        f"{MANIFEST}: wasmtime floor {floor} leaves the patched 48.x range; "
        "check the RustSec patched ranges for the new major and update this test"
    )


def test_regression_wasmtime_locked_versions_are_patched() -> None:
    packages = [pkg for pkg in _load(LOCKFILE).get("package", []) if pkg.get("name") == "wasmtime"]
    assert packages, f"{LOCKFILE}: no [[package]] named wasmtime is locked"
    for package in packages:
        locked = _version(package.get("version", ""))
        assert locked is not None, (
            f"{LOCKFILE}: wasmtime version {package.get('version')!r} is not a plain x.y.z"
        )
        assert locked >= FIXED, (
            f"{LOCKFILE}: wasmtime {locked} is below {FIXED}; releases before "
            "48.0.11 are affected by RUSTSEC-2026-0634, RUSTSEC-2026-0637 and 12 more"
        )
        assert locked < NEXT_MAJOR, (
            f"{LOCKFILE}: wasmtime {locked} is outside the patched range "
            f"[{FIXED}, {NEXT_MAJOR}); check the RustSec patched ranges and update this test"
        )
