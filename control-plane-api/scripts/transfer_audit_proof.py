"""Generate and independently verify a demo transfer offline (CAB-2561)."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import importlib.util
import json
import math
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import uuid4

VERIFIER = Path(__file__).resolve().parents[1] / "src/services/transfer_audit.py"
Clock = Callable[[], datetime]
Report = dict[str, Any]
TIME_ERROR = 5
STA_UNSYNC = 0x0040


def _load_verifier() -> ModuleType:
    """Load the journal without importing the application services package."""
    spec = importlib.util.spec_from_file_location("_transfer_audit", VERIFIER)
    if spec is None or spec.loader is None:
        raise ImportError(str(VERIFIER))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


audit = _load_verifier()


def _now() -> datetime:
    return datetime.now(UTC)


class _Timex(ctypes.Structure):
    """Common LP64 prefix of Linux and Darwin sys/timex.h, with space for both tails."""

    _fields_ = (
        ("modes", ctypes.c_uint),
        ("offset", ctypes.c_long),
        ("freq", ctypes.c_long),
        ("maxerror", ctypes.c_long),
        ("esterror", ctypes.c_long),
        ("status", ctypes.c_int),
        ("tail", ctypes.c_byte * 256),
    )


def _kernel_status(name: str) -> Report:
    library = ctypes.CDLL(None, use_errno=True)
    read = getattr(library, name)
    read.argtypes = [ctypes.POINTER(_Timex)]
    read.restype = ctypes.c_int
    data = _Timex(modes=0)  # Query only. Never set adjustment flags.
    state = read(ctypes.byref(data))
    if state < 0:
        raise OSError(ctypes.get_errno(), name)
    return {"state": state, "status": data.status, "maxerror_us": data.maxerror, "esterror_us": data.esterror}


def _local_command(name: str) -> str:
    executable = shutil.which(name)
    if not executable:
        raise FileNotFoundError(name)
    if name == "chronyc":
        # Explicit Unix socket prevents the default fallback to UDP. -n disables DNS.
        args = [executable, "-n", "-h", "/run/chrony/chronyd.sock", "tracking"]
    elif name == "timedatectl":
        args = [executable, "show", "-p", "NTP", "-p", "NTPSynchronized"]
    else:
        # Some ntpstat implementations use UDP even for localhost. Require OS isolation.
        sandbox = shutil.which("sandbox-exec") if sys.platform == "darwin" else None
        if not sandbox:
            raise OSError("no offline ntpstat sandbox")
        profile = (
            "(version 1)(allow default)(deny network*)"
            '(allow network-outbound (remote unix-socket (subpath "/private/var/run")))'
        )
        args = [sandbox, "-p", profile, executable]
    result = subprocess.run(  # noqa: S603
        args,
        env={"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
        capture_output=True,
        text=True,
        check=True,
        timeout=3,
    )
    return result.stdout


def _parse_status(name: str, output: str) -> Report:
    if name == "timedatectl":
        properties = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
        return {"ntp": properties["NTP"], "ntp_synchronized": properties["NTPSynchronized"]}
    if name == "ntpstat":
        match = re.search(r"^synchroni[sz]ed to (.+?) at stratum (\d+)\s*$", output, re.MULTILINE)
        if not match:
            raise ValueError("unrecognized ntpstat response")
        return {"reference_id": match[1], "stratum": int(match[2])}

    fields = {}
    for line in output.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip()] = value.strip()
    metrics: Report = {
        "leap_status": fields["Leap status"],
        "stratum": int(fields["Stratum"]),
        "reference_id": fields["Reference ID"].split(" ", 1)[0],
    }
    if "Last offset" in fields:
        offset = float(fields["Last offset"].split(" ", 1)[0])
        if not math.isfinite(offset):
            raise ValueError("invalid offset")
        metrics["offset_seconds"] = offset
    return metrics


def _synchronized(name: str, metrics: Report) -> bool:
    if name in {"adjtimex", "ntp_adjtime"}:
        return 0 <= metrics["state"] < TIME_ERROR and not metrics["status"] & STA_UNSYNC
    if name == "timedatectl":
        return metrics["ntp"] == metrics["ntp_synchronized"] == "yes"
    if not 1 <= metrics["stratum"] <= 15:
        return False
    reference = metrics["reference_id"].strip()
    if name == "ntpstat":
        return bool(reference)
    return (
        metrics["leap_status"] == "Normal"
        and re.fullmatch(r"[0-9A-Fa-f]{8}", reference) is not None
        and reference.upper() not in {"00000000", "7F7F0101"}
    )


def probe_clock_sync(
    *,
    clock: Clock = _now,
    command: Callable[[str], str] = _local_command,
    kernel: Callable[[str], Report] = _kernel_status,
) -> Report:
    """Read local synchronization state. An explicit negative verdict stops the search."""
    attempts: list[str] = []
    kernel_name = {"linux": "adjtimex", "darwin": "ntp_adjtime"}.get(sys.platform)
    probes = ["chronyc", "timedatectl", "ntpstat"]
    if kernel_name and ctypes.sizeof(ctypes.c_long) == 8:
        probes.append(kernel_name)

    selected = None
    metrics: Report = {}
    synced = False
    for name in probes:
        attempts.append(name)
        try:
            reading = kernel(name) if name == kernel_name else _parse_status(name, command(name))
            synced = _synchronized(name, reading)
        except subprocess.CalledProcessError as exc:
            # ntpstat exits 1 for an unsynchronized clock and 2 for an unknown state.
            if name == "ntpstat" and exc.returncode == 1:
                selected, metrics = name, {"exit_code": exc.returncode}
                break
            continue
        except (OSError, subprocess.SubprocessError, AttributeError, KeyError, ValueError):
            continue
        selected, metrics = name, reading
        break

    return {
        "synchronized": synced,
        "probe": selected,
        "attempts": attempts,
        "checked_at_utc": clock().astimezone(UTC).isoformat(),
        "metrics": metrics,
    }


def _variants(journal: Any) -> Iterator[tuple[str, str, str, str]]:
    """Yield name, JSONL, independent expectation and required verifier diagnostic."""
    head = journal.head_hash

    def encode(records: list[Report]) -> str:
        return "".join(audit._canonical_json(record) + "\n" for record in records)

    def records() -> list[Report]:
        return [event.to_dict() for event in journal.events]

    events = records()
    events[4]["payload"]["approver"] = "changed-reviewer"
    yield "edited", encode(events), head, "event #4 (seq 5): event_hash_mismatch"
    events[4]["event_hash"] = audit.compute_event_hash(events[4])
    yield "rehashed", encode(events), head, "event #5 (seq 6): prev_hash_mismatch"

    events = records()
    events[-1]["payload"]["recipient"] = "changed-recipient"
    events[-1]["event_hash"] = audit.compute_event_hash(events[-1])
    yield "terminal", encode(events), head, "chain: head_hash_mismatch"
    yield "truncated", encode(events[:-1]), head, "chain: head_hash_mismatch"

    for name, diagnostic in (
        ("rewritten", "chain: head_hash_mismatch"),
        ("source", "event #4 (seq 5): clock_source_mismatch"),
        ("timestamp", "event #4 (seq 5): invalid_timestamp"),
    ):
        events = records()
        if name == "rewritten":
            events[0]["payload"]["filename"] = "changed.txt"
        elif name == "source":
            events[4]["clock_source"] = "other-clock"
        else:
            events[4]["timestamp_utc"] = events[4]["timestamp_utc"].removesuffix("Z") + "+01:00"
        previous = audit.GENESIS_PREV_HASH
        for event in events:
            event["prev_hash"] = previous
            previous = event["event_hash"] = audit.compute_event_hash(event)
        # Isolate timestamp and source validation from the independent anchor check.
        yield name, encode(events), head if name == "rewritten" else previous, diagnostic


def _check_export(path: Path, data: str, head: str, source: str, diagnostic: str | None = None) -> Report:
    with path.open("x", encoding="utf-8") as file:
        file.write(data)
    args = [
        sys.executable,
        "-I",
        str(VERIFIER),
        str(path.resolve()),
        "--expected-head-hash",
        head,
        "--expected-clock-source",
        source,
    ]
    try:
        process = subprocess.run(args, text=True, capture_output=True, timeout=10, check=False)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"exit_code": None, "output": str(exc), "passed": False}
    output = process.stdout.strip()
    if diagnostic is None:
        expected = f"valid: 6 event(s), head_hash {head}, clock_sources {json.dumps([source])}"
        passed = process.returncode == 0 and output == expected
    else:
        passed = process.returncode == 1 and output.startswith("invalid: 1 issue(s)") and f"\n  {diagnostic}:" in output
    return {"exit_code": process.returncode, "output": output or process.stderr.strip(), "passed": passed}


def run_transfer_audit_proof(
    output_dir: Path,
    *,
    clock: Clock = _now,
    probe: Callable[[], Report] | None = None,
    allow_unverified_clock: bool = False,
) -> Report:
    """Return a structured verdict and keep the original export separate from all variants."""
    sync = probe() if probe else probe_clock_sync(clock=clock)
    verified = sync["synchronized"] is True
    report: Report = {
        "proof_valid": False,
        "clock_sync": sync,
        "clock_sync_verified": verified,
        "clock_source": None,
        "scenarios": {},
    }
    if not verified and not allow_unverified_clock:
        return report

    source = audit.CLOCK_SOURCE_NTP_UTC if verified else audit.CLOCK_SOURCE_SYSTEM_UTC
    content = b"STOA transfer audit demo\n"
    started = clock().astimezone(UTC)
    journal = audit.TransferAuditJournal(
        f"demo-{uuid4()}", hashlib.sha256(content).hexdigest(), clock_source=source, clock=clock
    )
    journal.append("deposit", {"size_bytes": len(content), "filename": "demo.txt"})
    journal.append("scan", {"scanner": "demo-scanner"})
    journal.append("verdict", {"scope": "complete", "size_bytes": len(content), "result": "clean"})
    journal.append("quarantine", {"reason": "manual review required"})
    journal.append("approval", {"approver": "demo-reviewer"})
    journal.append("release", {"mode": "pull", "recipient": "demo-recipient"})
    finished = clock().astimezone(UTC)
    timestamps = (datetime.fromisoformat(event.timestamp_utc) for event in journal.events)
    in_window = all(t.utcoffset() == timedelta(0) and started <= t <= finished for t in timestamps)
    head = journal.head_hash
    report.update(
        transfer_id=journal.transfer_id,
        event_count=len(journal),
        head_hash=head,
        clock_source=source,
        started_at_utc=started.isoformat(),
        finished_at_utc=finished.isoformat(),
        timestamps_valid=in_window,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    scenarios = report["scenarios"]
    scenarios["transfer"] = _check_export(output_dir / "transfer.jsonl", journal.to_jsonl(), head, source)
    for name, data, anchor, diagnostic in _variants(journal):
        scenarios[name] = _check_export(output_dir / f"{name}.jsonl", data, anchor, source, diagnostic)
    report["checks_passed"] = in_window and all(result["passed"] for result in scenarios.values())
    report["proof_valid"] = verified and report["checks_passed"]
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="Fresh directory outside the repository")
    parser.add_argument("--allow-unverified-clock", action="store_true", help="Allow a system-utc diagnostic only")
    args = parser.parse_args(argv)
    try:
        report = run_transfer_audit_proof(args.output_dir, allow_unverified_clock=args.allow_unverified_clock)
    except OSError as exc:
        print(json.dumps({"proof_valid": False, "error": str(exc)}))
        return 1
    print(json.dumps(report, indent=2))
    return 0 if report["proof_valid"] or (args.allow_unverified_clock and report["checks_passed"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
