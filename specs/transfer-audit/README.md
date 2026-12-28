# Transfer audit JSON Lines

A journal records one transfer in one or more UTF-8 lines. Each line contains
one JSON object followed by LF, including the last line. Use unique keys,
sort them recursively by Unicode code point and omit whitespace outside strings.
Write integers in decimal without a fraction or exponent. Keep non-ASCII text
in UTF-8 and preserve the original Unicode code points.

## Event fields

Validate each object against [the Draft 2020-12 schema](transfer-event.schema.json).
All nine fields are required. The canonical format rejects extra keys at the
root and in every payload. The [Python journal](../../control-plane-api/src/services/transfer_audit.py)
also supports extended payloads. Removing metadata from a recorded event changes its hash.

- `seq` starts at 1 and increases by one per line. It defines event order even if the clock moves backwards.
- Nonblank text has at least one character that is neither Unicode whitespace nor a separator from U+001C to U+001F.
- `transfer_id` is a nonblank identifier. It and `file_sha256`, the SHA-256 digest of the file bytes, stay constant.
- `timestamp_utc` is a UTC instant in `YYYY-MM-DDTHH:MM:SS.ffffffZ` form.
  `clock_source` is a nonblank clock label such as `system-utc` or `ntp-utc`.
- `event_type` determines the fields of the `payload` object.
- `prev_hash` links to the preceding event. `event_hash` covers the current event.
  All three digest fields use 64 lowercase hexadecimal characters.

| `event_type` | Required payload fields | Meaning |
| --- | --- | --- |
| `deposit` | `size_bytes` | File received, with its size in bytes as a nonnegative integer. |
| `scan` | `scanner` | Nonblank name of the scanner used. |
| `verdict` | `scope`, `size_bytes` | Scan coverage and nonnegative integer file size. `complete` is valid for any size. `partial` requires more than 2 GiB (2,147,483,648 bytes). |
| `quarantine` | `reason` | Nonblank explanation for holding the file. |
| `approval` | `approver` | Nonblank identifier of the reviewer who approved the transfer. |
| `release` | `mode` | File made available for retrieval. Only `pull` is allowed. |

## SHA-256 chain

Set the first `prev_hash` to 64 zeros. For each later event, copy the previous
`event_hash` into `prev_hash`. Compute `event_hash` as in `compute_event_hash`.

```python
body = {key: value for key, value in event.items() if key != "event_hash"}
canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
event["event_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
```

The hash includes `prev_hash` and excludes the line terminator. Serialize the full
event with the same JSON settings, then append LF. Run `verify_transfer_chain`
on the ordered records to check continuity, identity and hashes. Store the last
`event_hash` independently and pass it as `expected_head_hash` to detect a
truncated or fully rewritten chain.

## Reference vectors

Both valid vectors use zero-filled files and an `ntp-utc` test clock starting
at `2026-12-19T09:30:00.000000Z` and advancing one second per event.
`TransferAuditJournal.append` computes each hash and `to_jsonl()` writes the canonical lines.

| Vector | Expected result |
| --- | --- |
| [Complete](vectors/valid-complete.jsonl) | 1,024 bytes. Deposit, scan, complete verdict, approval and release. Head `5a77b35748ae65f9dd3cfa7ea8eac21bb153dff6d222ad10ca7f9b4b63d7b3e3`. |
| [Partial](vectors/valid-partial-over-2gib.jsonl) | 2,147,483,649 bytes. Deposit, scan, partial verdict and quarantine. Head `b3b6dc61a88b5e56ba52ae5f6fa1fb4a90e4693f3e2454b2438cdb8d6cf78db5`. |
| [Tampered](vectors/tampered-hash.jsonl) | Line 4 of the complete vector changes `approver` from `reviewer-a` to `reviewer-b` without rehashing. Every line passes the schema. Verification reports `event_hash_mismatch` at index 3, sequence 4. |

Verify the complete vector from the repository root with Python 3.11 or later.

```sh
python3 -I control-plane-api/src/services/transfer_audit.py specs/transfer-audit/vectors/valid-complete.jsonl \
  --expected-head-hash 5a77b35748ae65f9dd3cfa7ea8eac21bb153dff6d222ad10ca7f9b4b63d7b3e3
```
