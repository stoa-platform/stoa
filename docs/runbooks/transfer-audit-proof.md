# Verify a demo transfer audit trail

Run from the repository root with Python 3.11 or later on a trusted, time-synchronized host.
The generator and the standalone verifier use only the standard library. The generator
records a synthetic transfer locally. It needs no running API, database or remote time server.

## Capture the proof

Use a fresh private directory outside the checkout for each run. The script opens each
JSONL file exclusively to prevent overwriting a previous run. It writes one JSON report
to standard output.

```bash
PROOF_DIR="$(mktemp -d)"
python3 -I -B control-plane-api/scripts/transfer_audit_proof.py \
  --output-dir "$PROOF_DIR" > "$PROOF_DIR/report.json"
cat "$PROOF_DIR/report.json"
```

Require exit 0, `proof_valid: true`, `clock_sync_verified: true`, `timestamps_valid: true`
and `clock_source: "ntp-utc"`. Check that every scenario passed. The six records in
`transfer.jsonl` cover deposit, scan, verdict, quarantine, approval and release by pull.
Each UTC timestamp must fall between `started_at_utc` and `finished_at_utc`, inclusive.
Sequence numbers define order. Two events can have the same timestamp.

At capture time, have an independent operator record the transfer ID, event count,
head hash, expected clock source and clock observation in a protected audit store
that the journal writer cannot edit. The script keeps the original head in memory
before checking any copy. The local report alone cannot protect that anchor after the run.

## Recheck the exported file

Obtain `HEAD_HASH` from the independent record and confirm the recorded source is
`ntp-utc`. Use a trusted copy of the verifier. It starts in an isolated Python process
without loading the application.

```bash
python3 -I control-plane-api/src/services/transfer_audit.py \
  "$PROOF_DIR/transfer.jsonl" --expected-head-hash "$HEAD_HASH" \
  --expected-clock-source ntp-utc
```

Expect exit 0 and a valid verdict with six events, the recorded head and only
`ntp-utc`. Exit 1 means invalid data. Exit 2 means unreadable input or invalid
arguments. The generator repeats this check on separate files and records the
exit code, output and whether the result matched expectations under `scenarios`.

| File | Change | Expected first issue (exit 1) |
| --- | --- | --- |
| `edited.jsonl` | Change the approver without updating the hash | `event_hash_mismatch` at sequence 5 |
| `rehashed.jsonl` | Recompute only the changed approval hash | `prev_hash_mismatch` at sequence 6 |
| `terminal.jsonl` | Change the recipient and rehash the pull release | `head_hash_mismatch` |
| `truncated.jsonl` | Drop the release | `head_hash_mismatch` |
| `rewritten.jsonl` | Change the deposit and rebuild all links | `head_hash_mismatch` |
| `source.jsonl` | Change the approval clock label and rebuild | `clock_source_mismatch` at sequence 5 |
| `timestamp.jsonl` | Use a non-UTC offset and rebuild | `invalid_timestamp` at sequence 5 |

Keep the original anchor for the first five checks. For the last two **test fixtures only**,
use the final hash of that rebuilt fixture to isolate the time check. Keep the expected source
unchanged. Never derive the production anchor from the journal under review.

## Check the same events through the API

Use an authenticated API client with the `cpi-admin` or `tenant-admin` role.
Send the following command's JSON output as the application/json body of
`POST /v1/audit/transfers/verify`. This is a separate operator check. The offline
generator makes no HTTP requests.

```bash
python3 - "$PROOF_DIR/transfer.jsonl" "$HEAD_HASH" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as journal:
    events = [json.loads(line) for line in journal]
print(json.dumps({"events": events, "expected_head_hash": sys.argv[2],
                  "expected_clock_source": "ntp-utc"}))
PY
```

Expect HTTP 200 with `valid: true`, `event_count: 6`, the recorded `transfer_id`
and `head_hash`, `clock_sources: ["ntp-utc"]` and a null `error`. Repeat with the
variants above. Invalid chains return HTTP 200 with `valid: false`, null identity
and head, an empty source list and the first issue in `error`.

Omitting the optional source allows mixed labels and returns distinct sources in
first-seen order for valid chains. A blank label, a label over 128 characters or more
than 1,000 events returns HTTP 422. Bodies over 1 MiB return 413. A viewer receives 403.

## Interpret the host clock observation

The fail-closed policy requires confirmation before recording `ntp-utc`. Inspect
`clock_sync.attempts`, `probe`, `checked_at_utc`, `synchronized` and `metrics`.
The probes are read-only and use local state. Missing commands, denied access,
timeouts and incomplete replies can cause fallback to the next probe.

1. `chronyc -n -h /run/chrony/chronyd.sock tracking` uses only the Unix socket
   with name resolution disabled. Check the leap status, stratum, reference ID
   and last offset in seconds when available.
2. `timedatectl show -p NTP -p NTPSynchronized` reads local service properties.
   Both must be yes. An enabled service alone cannot confirm synchronization.
3. Some `ntpstat` versions use UDP, even on localhost. The script only runs it
   under a network-restricting macOS sandbox when available. Elsewhere it skips
   the command. A positive reply must identify the reference and a valid stratum.
4. On 64-bit Linux, `adjtimex` reads kernel discipline. macOS uses `ntp_adjtime`.
   Both use zero modes. Check the return state, status flags, `maxerror_us`
   and `esterror_us`. A failed call, `TIME_ERROR` or `STA_UNSYNC` cannot attest sync.

An explicit negative verdict or exhaustion of the probes stops the normal run with
exit 1 and `proof_valid: false`. A distroless or restricted container may lack both
utilities and kernel access. Use a synchronized host for the proof. To inspect the
chain alone when synchronization cannot be confirmed, run a separate diagnostic.

```bash
python3 -I -B control-plane-api/scripts/transfer_audit_proof.py \
  --output-dir "$(mktemp -d)" --allow-unverified-clock
```

A successful diagnostic can exit 0 with `system-utc`. In that case
`clock_sync.synchronized`, `clock_sync_verified` and `proof_valid` are all false.
A verified host still produces the normal proof.

## Trust boundaries and format

The SHA-256 chain starts with 64 zeros. The independent head detects a truncated
or rebuilt chain. The hashes cover canonical event values, not JSON whitespace.
The CLI and API check recorded labels and UTC offsets. Only the generator observes
host synchronization at capture time. This observation relies on the host and local
tools. It provides neither a signed timestamp from an RFC 3161 authority nor a
qualified electronic timestamp or a guarantee of absolute time accuracy.

The reference format is `control-plane-api/src/services/transfer_audit.py`
(`EVENT_FIELDS`, `_canonical_json`, `compute_event_hash`). No separate CAB-3224
schema or hash vectors were available in this checkout. Recheck interoperability
when those artifacts become available.
