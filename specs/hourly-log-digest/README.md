# Hourly log digest contract (v1)

- **Ticket**: CAB-3131, sub-ticket 01 of CAB-3061.
- **Contract version**: `schema_version` = `1`.
- **Status**: Proposed. The field names, coefficients, thresholds and grace period below are the normative proposals of v1. They are not existing production parameters, and calibrating them against authorised data is future work.

This contract turns an hourly log extract into a digest that anyone can reproduce. Each digest is classified as calm, ambiguous or certain anomaly. Given the same extracts and the same evaluation context, two independent consumers MUST produce the same score, flags and classification. They need no network access, external service or machine-learning model to do it.

The key words MUST, MUST NOT, SHOULD and MAY are used as described in RFC 2119.

| Path | Content |
|---|---|
| `README.md` | This contract and its local validation commands. |
| `examples/` | Seven synthetic JSON corpora covering every class and edge case (section 11). |
| `tests/` | Regression tests. They rebuild every expected digest from the rules below. |

Related references: the UAC contract layout in [`../uac/README.md`](../uac/README.md) and [`../uac/examples/`](../uac/examples/), the canonical telemetry concepts in [`../../docs/observability/telemetry-contract.md`](../../docs/observability/telemetry-contract.md), structured log fields (`timestamp`, `level`) in [`../../docs/OBSERVABILITY.md`](../../docs/OBSERVABILITY.md), and synthetic verification scenarios in [`../../docs/observability/phase-6-smoke-fixtures.md`](../../docs/observability/phase-6-smoke-fixtures.md).

## Scope

In scope:

- The version 1 JSON input and output contract.
- Required fields, types, allowed values and consistency constraints.
- Hourly windows, the evaluation reference instant and the grace period.
- The score, flags, thresholds and rule priority.
- Deduplication of extracts and handling of conflicting contents.
- The distinction between a missing extract, an empty extract and an invalid extract.
- Synthetic examples and the commands that validate them locally.

Out of scope:

- Collecting, transporting, storing or processing logs.
- A classification engine, a scheduler or a digest service. The regression tests contain a minimal reference evaluator, used only as a test oracle.
- Changes to log producers or to existing telemetry contracts.
- Credentials, secrets and real data.
- API calls, external services and AI models.
- Alerting, notifications and publication.
- Changes to CI workflows, the `Makefile` or existing scripts.
- Deployment, migrations and infrastructure.
- Deduplicating individual events before aggregation.

## 1. General conventions

1. Documents are JSON (RFC 8259) encoded in UTF-8.
2. The integer `schema_version` carries the contract version, and its value is `1`. Changing a field, a coefficient, a threshold or the grace period requires a new version.
3. A timestamp is a UTC string in the exact form `YYYY-MM-DDTHH:mm:ssZ`. It matches `^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$` and denotes a valid calendar date and time of day: hours `00`–`23`, minutes `00`–`59`, seconds `00`–`59`. Fractional seconds, numeric offsets such as `+00:00` and a lowercase `t` or `z` are invalid. The form is fixed, so two timestamps denote the same instant exactly when their strings are equal.
4. A window is half-open: `[window_start, window_end)`. An event at instant `t` belongs to the window when `window_start <= t < window_end`. An event that falls exactly on a boundary belongs only to the window that starts at that boundary.
5. `window_start` is aligned on a full UTC hour, so its minutes and seconds are `00`.
6. `window_end` equals `window_start` plus 3600 seconds.
7. Identifiers are case-sensitive and compared code point by code point. No implicit normalization happens: no case folding, no trimming, no Unicode normalization.
8. A counter is a JSON integer from `0` to `2147483647` inclusive. Here an integer is a JSON number written without a fraction or an exponent. `1.5`, `2.0` and `2e0` are not integers, and neither are booleans or strings. Use at least 64-bit integer arithmetic for sums: each counter fits in 32 bits, but their sum may not.
9. A missing required field, a `null` value, a wrong type or an unknown property is rejected. No input field is nullable.
10. A JSON object that repeats a member name is rejected, because JSON parsers disagree on which value wins.
11. Results MUST NOT depend on the time zone of the machine, the current time, the order of JSON properties, whitespace or the order of extracts.
12. Examples contain synthetic data only.

## 2. Extract schema (input)

An extract aggregates the log events of one source over one hourly window.

| Field | JSON type | Presence | Constraint |
|---|---|---|---|
| `schema_version` | integer | required | `1`. |
| `source_id` | string | required | Stable source identifier, 1 to 128 characters, matching `^[A-Za-z0-9._-]+$`. |
| `window_start` | string | required | Timestamp aligned on a full UTC hour. |
| `window_end` | string | required | `window_start` + 3600 s. Excluded from the window. |
| `total_count` | integer | required | Counter. Total number of events in the window. |
| `warning_count` | integer | required | Counter. Number of warning events. |
| `error_count` | integer | required | Counter. Number of error events. |
| `critical_count` | integer | required | Counter. Number of critical or fatal events. |

No other property is allowed. The severity counters are mutually exclusive. Every event counts once in `total_count` and at most once in one severity counter, so the following constraint is mandatory:

```text
warning_count + error_count + critical_count <= total_count
```

Producers map log levels to counters as follows. The level comparison is ASCII case-insensitive and matches whole tokens only.

| Log level | Counter |
|---|---|
| `WARN`, `WARNING` | `warning_count` |
| `ERROR` | `error_count` |
| `CRITICAL`, `FATAL` | `critical_count` |
| Any other level, for example `DEBUG` or `INFO` | `total_count` only |

An extract whose counters are all zero is valid. It shows that the source delivered an extract for the window and that the window held no events.

```json
{
  "schema_version": 1,
  "source_id": "synthetic-service-a",
  "window_start": "2026-12-20T10:00:00Z",
  "window_end": "2026-12-20T11:00:00Z",
  "total_count": 900,
  "warning_count": 0,
  "error_count": 1,
  "critical_count": 0
}
```

## 3. Evaluation context

Each evaluation receives its parameters explicitly, independently of the content of the extracts. It never reads the system clock.

| Parameter | JSON type | Presence | Constraint |
|---|---|---|---|
| `source_id` | string | required | Expected source. Same rule as the extract `source_id`. |
| `window_start` | string | required | Expected window start, aligned on a full UTC hour. |
| `window_end` | string | required | Expected window end, `window_start` + 3600 s. |
| `evaluated_at` | string | required | Reference instant of the evaluation, with `evaluated_at >= window_end`. |
| `extracts` | array | required | Extracts available at `evaluated_at`. May be empty. Each element is checked against section 2. |

No other property is allowed. An invalid context is a caller error. It is rejected before any classification and produces no digest. This differs from `status` = `invalid`, which reports invalid extracts inside a valid context.

The **expected key** is the triple `(source_id, window_start, window_end)` of the context.

## 4. Digest schema (output)

An evaluation of one source over one window produces exactly one JSON object with exactly these properties:

| Field | JSON type | Presence | Constraint |
|---|---|---|---|
| `schema_version` | integer | required | `1`. |
| `source_id` | string | required | Copied from the context. |
| `window_start` | string | required | Copied from the context. |
| `window_end` | string | required | Copied from the context. |
| `evaluated_at` | string | required | Copied from the context. |
| `status` | string | required | `ok`, `pending`, `missing`, `invalid` or `conflict`. |
| `classification` | string or `null` | required | `calme`, `ambigu` or `anomalie_sure` when `status` = `ok`, otherwise `null`. |
| `score` | integer or `null` | required | Integer from 0 to 100 when `status` = `ok`, otherwise `null`. |
| `flags` | array of strings | required | Flags from section 6, each at most once, sorted in ascending lexicographic (code point) order. May be empty. |
| `duplicate_count` | integer | required | Number of identical valid copies discarded, `>= 0`. |

| `status` | Meaning |
|---|---|
| `ok` | Exactly one distinct valid content exists for the expected key, and it has been classified. |
| `pending` | No matching extract, and the grace period has not expired. |
| `missing` | No matching extract, and the grace period has expired. |
| `invalid` | At least one extract breaks the contract in section 2. |
| `conflict` | Several distinct valid contents share the expected key. |

The classification values are machine values fixed by the contract and are never translated:

| Machine value | Level | Score range |
|---|---|---|
| `calme` | calm | 0–9 |
| `ambigu` | ambiguous | 10–49 |
| `anomalie_sure` | certain anomaly | 50–100 |

Only `status` = `ok` allows a non-null `classification` and `score`. Every other status requires `classification: null` and `score: null`. A missing, invalid or conflicting extract MUST NOT be reported as a calm period.

## 5. Score

For the single valid content retained after deduplication:

```text
score = min(100,
            10 × min(warning_count, 3)
          + 25 × min(error_count, 4)
          + 100 × min(critical_count, 1))
```

The score uses integer operations only. No learning, history, dynamic coefficient or environment-dependent threshold is involved.

The caps keep warnings alone from ever reaching a certain anomaly, since warnings score at most 30. One critical event scores 100, and so do four errors. With the v1 coefficients, the only values below 50 that the score can reach are 0, 10, 20, 25, 30, 35 and 45. Calm therefore means a score of exactly 0 in practice, and 45 is the highest ambiguous score. The decision table still uses the declared ranges, so the thresholds do not depend on coefficient arithmetic.

Reference results for one valid extract with a consistent `total_count`:

| `warning_count` | `error_count` | `critical_count` | `score` | `classification` |
|---:|---:|---:|---:|---|
| 0 | 0 | 0 | 0 | `calme` |
| 1 | 0 | 0 | 10 | `ambigu` |
| 0 | 1 | 0 | 25 | `ambigu` |
| 3 | 0 | 0 | 30 | `ambigu` |
| 2 | 1 | 0 | 45 | `ambigu` |
| 0 | 2 | 0 | 50 | `anomalie_sure` |
| 0 | 0 | 1 | 100 | `anomalie_sure` |
| 10 | 10 | 10 | 100 | `anomalie_sure` |

## 6. Flags

| Flag | Exact condition |
|---|---|
| `EMPTY_EXTRACT` | The retained valid extract has `total_count` = 0. |
| `HAS_WARNINGS` | The retained extract has `warning_count` > 0. |
| `HAS_ERRORS` | The retained extract has `error_count` > 0. |
| `HAS_CRITICAL` | The retained extract has `critical_count` > 0. |
| `DUPLICATE_EXTRACT` | At least one identical valid copy was discarded, so `duplicate_count` > 0. |
| `CONFLICTING_EXTRACT` | Several distinct valid contents share the expected key. |
| `INVALID_EXTRACT` | At least one extract in the batch breaks the input contract. |
| `WAITING_FOR_EXTRACT` | No matching extract, and the grace period has not expired. |
| `MISSING_EXTRACT` | No matching extract when the grace period expires or later. |

The content flags `EMPTY_EXTRACT`, `HAS_WARNINGS`, `HAS_ERRORS` and `HAS_CRITICAL` are computed only when a single content can be classified, that is when `status` = `ok`. `DUPLICATE_EXTRACT` is added whenever `duplicate_count` > 0, including in a conflict. `EMPTY_EXTRACT` never appears with a `HAS_*` flag, because the sum constraint forces every severity counter to 0 when `total_count` = 0.

| `status` | Allowed flags |
|---|---|
| `ok` | Content flags, plus `DUPLICATE_EXTRACT` when copies were discarded. The array is empty for a calm, non-empty, unduplicated extract. |
| `conflict` | `CONFLICTING_EXTRACT`, plus `DUPLICATE_EXTRACT` when copies were discarded. |
| `invalid` | `INVALID_EXTRACT` only. |
| `pending` | `WAITING_FOR_EXTRACT` only. |
| `missing` | `MISSING_EXTRACT` only. |

In ascending order, the full flag set sorts as `CONFLICTING_EXTRACT`, `DUPLICATE_EXTRACT`, `EMPTY_EXTRACT`, `HAS_CRITICAL`, `HAS_ERRORS`, `HAS_WARNINGS`, `INVALID_EXTRACT`, `MISSING_EXTRACT`, `WAITING_FOR_EXTRACT`.

## 7. Decision table

Rules are evaluated in order, and the first rule that applies sets the result.

| Rule | Condition | `status` | `classification` | `score` |
|---:|---|---|---|---|
| 1 | At least one invalid extract in the batch | `invalid` | `null` | `null` |
| 2 | Several distinct valid contents for the expected key | `conflict` | `null` | `null` |
| 3 | No matching extract, grace period not expired | `pending` | `null` | `null` |
| 4 | No matching extract, grace period expired | `missing` | `null` | `null` |
| 5 | One retained content, score from 50 to 100 inclusive | `ok` | `anomalie_sure` | computed |
| 6 | One retained content, score from 10 to 49 inclusive | `ok` | `ambigu` | computed |
| 7 | One retained content, score from 0 to 9 inclusive | `ok` | `calme` | computed |

A valid empty extract produces `ok`, `calme`, a score of `0` and the flag `EMPTY_EXTRACT`.

## 8. Deduplication

The logical key of an extract is the triple:

```text
(source_id, window_start, window_end)
```

An evaluation runs these steps:

1. Validate the context (section 3) and every element of `extracts` (section 2).
2. If any element is invalid, produce `invalid` with the flag `INVALID_EXTRACT` and `duplicate_count` = 0. Validation comes before key matching, so an invalid element is never filtered out by its key, because the key of an invalid extract cannot be trusted.
3. Among the valid extracts, keep only those whose key exactly equals the expected key.
4. Group the kept extracts by structural equality of all their properties. Property order and whitespace are irrelevant. Strings compare code point by code point, and integers compare by value. One practical canonical form serializes the object with sorted keys and no insignificant whitespace.
5. In each group of identical contents, keep one instance and count the extra copies.
6. Set `duplicate_count` to the total number of extra copies across all groups.
7. If several distinct contents remain, produce `conflict` with `CONFLICTING_EXTRACT`.
8. If exactly one content remains, compute its score once.
9. If no content remains, apply the absence rules in section 9.

Counters from two extracts with the same key MUST NOT be added together. No content may be chosen by arrival order, position in the array or recency.

Deduplication applies to hourly extracts. Deduplicating individual events before aggregation is out of scope.

## 9. Missing extract detection

The v1 grace period is 300 seconds after the window closes:

```text
deadline = window_end + 300 seconds
```

| Situation | Expected result |
|---|---|
| No matching extract and `evaluated_at < deadline` | `pending`, flag `WAITING_FOR_EXTRACT`. |
| No matching extract and `evaluated_at >= deadline` | `missing`, flag `MISSING_EXTRACT`. |
| A valid matching extract, even one available after the deadline | Normal classification with `status` = `ok`. |
| A valid matching extract with every counter at zero | `ok`, `calme`, score `0`, flag `EMPTY_EXTRACT`. |

For example, take a window from `2026-12-20T10:00:00Z` to `2026-12-20T11:00:00Z` with no matching extract:

| `evaluated_at` | `status` | `flags` |
|---|---|---|
| `2026-12-20T11:00:00Z` | `pending` | `WAITING_FOR_EXTRACT` |
| `2026-12-20T11:04:59Z` | `pending` | `WAITING_FOR_EXTRACT` |
| `2026-12-20T11:05:00Z` | `missing` | `MISSING_EXTRACT` |
| `2026-12-20T11:05:01Z` | `missing` | `MISSING_EXTRACT` |

Every row has a `null` classification and score. An extract for another source or for an adjacent window never satisfies the expected key. Such an extract is discarded at step 3 without adding a flag, and it does not change these results.

Each evaluation is independent and stateless. When an extract arrives late, the window can be evaluated again. No persistence and no alert emission are required. A re-evaluation with an empty extract after a `missing` result yields `ok`, `calme`, score `0` and only the flag `EMPTY_EXTRACT`.

## 10. Edge cases

- **Empty batch**: `extracts` = `[]` is valid and leads to rule 3 or rule 4.
- **Empty extract versus absence**: a valid extract with every counter at zero is `ok` and `calme`. It is never confused with `pending` or `missing`.
- **Invalid element for another key**: the whole batch is still `invalid` (step 2).
- **Invalid element next to a valid matching extract**: the result is `invalid`, never `calme`. `duplicate_count` stays `0`, even if valid copies are present.
- **Non-object element** in `extracts`, such as a string: invalid.
- **Integral float** such as `2.0`, and **boolean** counters: invalid.
- **Maximum counters**: `2147483647` is valid. Three severity counters at the maximum exceed `total_count`, which makes the extract invalid.
- **`source_id` length**: 128 characters is valid, 129 is invalid.
- **`source_id` differing only by case**: this is a different source, so the extract does not match.
- **Duplicates inside a conflict**: the result is `conflict` with `DUPLICATE_EXTRACT`, and `duplicate_count` sums the extra copies of every group.
- **Same score, different content**: two extracts that differ only in `total_count` are in conflict.
- **Same content, different key**: an extract with the same counters for another source is not a copy.
- **`evaluated_at` equal to `window_end`**: `pending`.
- **`evaluated_at` equal to the deadline**: `missing`.
- **Midnight and year-end crossings**: `2026-12-31T23:00:00Z` to `2027-01-01T00:00:00Z` is a valid window. So is `29 February` in a leap year, while `2026-02-29` and `2026-02-30` are invalid dates.
- **End boundary**: `window_end` written as the inclusive `10:59:59` gives a 3599-second window, which is invalid. A window that starts off the hour, or that lasts two hours, is invalid too.
- **Future windows**: extracts are not compared with `evaluated_at`. An extract for a later window simply does not match the expected key.
- **Repeated member names** inside one JSON object: invalid (section 1).

## 11. Example corpus

Every file holds a root object with a non-empty `cases` array and no other property. Each case has exactly three properties:

| Property | Content |
|---|---|
| `id` | Unique, stable kebab-case identifier of the scenario. |
| `input` | A valid evaluation context, including its extracts. |
| `expected` | The complete expected digest. |

Negative examples remain syntactically valid JSON documents. Every intentional contract violation sits in `input.extracts`, and the expected digest names the rejection explicitly. Sources are fictitious and use the `synthetic-` prefix. Extracts carry aggregated counters only: no raw message, host, address or customer data.

| File | Required scenarios |
|---|---|
| `examples/01-calme.json` | Activity with no warning or error, then an empty extract. |
| `examples/02-ambigu.json` | One warning, one isolated error, several warnings without an error. |
| `examples/03-anomalie-sure.json` | Two errors, one critical event, combined severities reaching the cap. |
| `examples/04-invalides.json` | A missing field, a wrong type, a negative counter, a fractional counter, an inconsistent sum, an invalid timestamp, a wrong window, an unknown version and an extra property. |
| `examples/05-doublons.json` | Identical copies, reordered properties, three identical copies, conflicting contents, the reversed order of extracts. |
| `examples/06-absence.json` | An empty batch before, at and after the deadline, another source, adjacent windows, late arrival. |
| `examples/07-limites.json` | Scores of 0, 10, 30, 45, 50 and 100, saturation, crossing midnight UTC, the excluded window end. |

The file names are fixed by the contract's list of allowed files. The tables below map each case to the rule that decides it and to its expected digest. In every case, `schema_version`, `source_id`, `window_start`, `window_end` and `evaluated_at` are copied from `input`.

#### `01-calme.json`

| Case `id` | Scenario | Rule | `status` | `classification` | `score` | `flags` | `duplicate_count` |
|---|---|---:|---|---|---:|---|---:|
| `calm-activity-without-warnings` | Activity with no warning, error or critical event | 7 | `ok` | `calme` | `0` | none | 0 |
| `calm-empty-extract` | Valid extract with every counter at zero | 7 | `ok` | `calme` | `0` | `EMPTY_EXTRACT` | 0 |

#### `02-ambigu.json`

| Case `id` | Scenario | Rule | `status` | `classification` | `score` | `flags` | `duplicate_count` |
|---|---|---:|---|---|---:|---|---:|
| `ambiguous-single-warning` | One warning | 6 | `ok` | `ambigu` | `10` | `HAS_WARNINGS` | 0 |
| `ambiguous-isolated-error` | One isolated error | 6 | `ok` | `ambigu` | `25` | `HAS_ERRORS` | 0 |
| `ambiguous-several-warnings-without-error` | Six warnings, no error (warning cap reached) | 6 | `ok` | `ambigu` | `30` | `HAS_WARNINGS` | 0 |

#### `03-anomalie-sure.json`

| Case `id` | Scenario | Rule | `status` | `classification` | `score` | `flags` | `duplicate_count` |
|---|---|---:|---|---|---:|---|---:|
| `anomaly-two-errors` | Two errors | 5 | `ok` | `anomalie_sure` | `50` | `HAS_ERRORS` | 0 |
| `anomaly-single-critical` | One critical event | 5 | `ok` | `anomalie_sure` | `100` | `HAS_CRITICAL` | 0 |
| `anomaly-combined-severities-capped` | 3 warnings, 2 errors, 1 critical: raw sum 180, capped at 100 | 5 | `ok` | `anomalie_sure` | `100` | `HAS_CRITICAL`, `HAS_ERRORS`, `HAS_WARNINGS` | 0 |

#### `04-invalides.json`

| Case `id` | Scenario | Rule | `status` | `classification` | `score` | `flags` | `duplicate_count` |
|---|---|---:|---|---|---:|---|---:|
| `invalid-missing-field` | `critical_count` is absent | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-wrong-type` | `total_count` is a string | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-boolean-counter` | `warning_count` is a boolean | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-null-counter` | `error_count` is `null` | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-negative-counter` | `warning_count` is -1 | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-fractional-counter` | `error_count` is 1.5 | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-integral-float-counter` | `error_count` is written `2.0` | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-counter-above-maximum` | `total_count` is 2147483648 | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-inconsistent-sum` | Severity counters sum to 4 with `total_count` 3 | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-timestamp-calendar` | `window_start` is 30 February | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-timestamp-offset` | `window_start` uses `+00:00` instead of `Z` | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-window-duration` | Window lasts two hours | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-unknown-version` | `schema_version` is 2 | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-extra-property` | Unknown property `comment` | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-source-id-pattern` | `source_id` contains spaces | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-entry-not-object` | An element of `extracts` is a string | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-unrelated-entry-rejects-batch` | Valid matching extract plus an invalid extract for another source | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `invalid-with-duplicate-copies` | Two identical valid copies plus one invalid extract | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |

#### `05-doublons.json`

| Case `id` | Scenario | Rule | `status` | `classification` | `score` | `flags` | `duplicate_count` |
|---|---|---:|---|---|---:|---|---:|
| `duplicate-two-identical-copies` | Two identical copies of an extract with one error | 6 | `ok` | `ambigu` | `25` | `DUPLICATE_EXTRACT`, `HAS_ERRORS` | 1 |
| `duplicate-reordered-properties` | Same content, properties in reverse order | 6 | `ok` | `ambigu` | `25` | `DUPLICATE_EXTRACT`, `HAS_ERRORS` | 1 |
| `duplicate-three-identical-copies` | Three identical copies | 6 | `ok` | `ambigu` | `25` | `DUPLICATE_EXTRACT`, `HAS_ERRORS` | 2 |
| `duplicate-empty-extract-copies` | Two identical empty extracts | 7 | `ok` | `calme` | `0` | `DUPLICATE_EXTRACT`, `EMPTY_EXTRACT` | 1 |
| `duplicate-other-source-not-counted` | Same counters for another source are not a copy | 6 | `ok` | `ambigu` | `25` | `HAS_ERRORS` | 0 |
| `conflict-distinct-counters` | Two valid contents with different error counts | 2 | `conflict` | `null` | `null` | `CONFLICTING_EXTRACT` | 0 |
| `conflict-distinct-counters-reversed-order` | Same pair as above, reversed order | 2 | `conflict` | `null` | `null` | `CONFLICTING_EXTRACT` | 0 |
| `conflict-with-duplicate-copy` | Two copies of one content plus a distinct content | 2 | `conflict` | `null` | `null` | `CONFLICTING_EXTRACT`, `DUPLICATE_EXTRACT` | 1 |
| `conflict-same-score-different-total` | Contents differ only by `total_count` | 2 | `conflict` | `null` | `null` | `CONFLICTING_EXTRACT` | 0 |

#### `06-absence.json`

| Case `id` | Scenario | Rule | `status` | `classification` | `score` | `flags` | `duplicate_count` |
|---|---|---:|---|---|---:|---|---:|
| `absence-pending-at-window-end` | Empty batch at `window_end` | 3 | `pending` | `null` | `null` | `WAITING_FOR_EXTRACT` | 0 |
| `absence-pending-before-deadline` | Empty batch one second before the deadline | 3 | `pending` | `null` | `null` | `WAITING_FOR_EXTRACT` | 0 |
| `absence-missing-at-deadline` | Empty batch at the deadline | 4 | `missing` | `null` | `null` | `MISSING_EXTRACT` | 0 |
| `absence-missing-after-deadline` | Empty batch one second after the deadline | 4 | `missing` | `null` | `null` | `MISSING_EXTRACT` | 0 |
| `absence-other-source-ignored` | Only another source delivered, before the deadline | 3 | `pending` | `null` | `null` | `WAITING_FOR_EXTRACT` | 0 |
| `absence-source-case-differs` | Source differs from the expected one only by case | 4 | `missing` | `null` | `null` | `MISSING_EXTRACT` | 0 |
| `absence-adjacent-windows-ignored` | Only the previous and next windows delivered | 4 | `missing` | `null` | `null` | `MISSING_EXTRACT` | 0 |
| `absence-late-arrival-empty-extract` | Empty extract arrives after a `missing` evaluation | 7 | `ok` | `calme` | `0` | `EMPTY_EXTRACT` | 0 |

#### `07-limites.json`

| Case `id` | Scenario | Rule | `status` | `classification` | `score` | `flags` | `duplicate_count` |
|---|---|---:|---|---|---:|---|---:|
| `boundary-score-0` | Score 0, the only calm value reachable in v1 | 7 | `ok` | `calme` | `0` | none | 0 |
| `boundary-score-10` | Score 10, lowest ambiguous value | 6 | `ok` | `ambigu` | `10` | `HAS_WARNINGS` | 0 |
| `boundary-score-30` | Score 30, three warnings | 6 | `ok` | `ambigu` | `30` | `HAS_WARNINGS` | 0 |
| `boundary-score-45` | Score 45, highest ambiguous value reachable in v1 | 6 | `ok` | `ambigu` | `45` | `HAS_ERRORS`, `HAS_WARNINGS` | 0 |
| `boundary-score-50` | Score 50, lowest certain anomaly value | 5 | `ok` | `anomalie_sure` | `50` | `HAS_ERRORS` | 0 |
| `boundary-score-100` | Score 100 from one critical event | 5 | `ok` | `anomalie_sure` | `100` | `HAS_CRITICAL` | 0 |
| `saturation-warnings-only` | 4000 warnings stay capped at 30 | 6 | `ok` | `ambigu` | `30` | `HAS_WARNINGS` | 0 |
| `saturation-all-severities` | 10 warnings, 10 errors, 10 critical events | 5 | `ok` | `anomalie_sure` | `100` | `HAS_CRITICAL`, `HAS_ERRORS`, `HAS_WARNINGS` | 0 |
| `saturation-maximum-counter-values` | `total_count` and `error_count` at 2147483647 | 5 | `ok` | `anomalie_sure` | `100` | `HAS_ERRORS` | 0 |
| `saturation-sum-exceeds-total-at-maximum` | Three severity counters at 2147483647 exceed `total_count` | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `boundary-source-id-max-length` | `source_id` of 128 characters | 7 | `ok` | `calme` | `0` | none | 0 |
| `boundary-source-id-too-long` | `source_id` of 129 characters | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `midnight-crossing-year-end` | Window from 23:00 on 31 December to 00:00 on 1 January | 6 | `ok` | `ambigu` | `10` | `HAS_WARNINGS` | 0 |
| `window-end-excluded-previous-window` | Event at 00:00:00 is counted in the next window only | 4 | `missing` | `null` | `null` | `MISSING_EXTRACT` | 0 |
| `window-end-excluded-next-window` | The window starting at 00:00:00 holds that event | 6 | `ok` | `ambigu` | `25` | `HAS_ERRORS` | 0 |
| `window-inclusive-end-rejected` | `window_end` written as the inclusive 10:59:59 | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `window-not-aligned-rejected` | Window starts at 10:30:00 | 1 | `invalid` | `null` | `null` | `INVALID_EXTRACT` | 0 |
| `timestamp-leap-day-valid` | Window on 29 February of a leap year | 7 | `ok` | `calme` | `0` | none | 0 |

## 12. Local validation

Run these commands from the repository root with `jq` installed. Each per-file command checks that the file holds a single JSON object:

```sh
jq -es 'select(length == 1 and (.[0] | type == "object"))' specs/hourly-log-digest/examples/01-calme.json
jq -es 'select(length == 1 and (.[0] | type == "object"))' specs/hourly-log-digest/examples/02-ambigu.json
jq -es 'select(length == 1 and (.[0] | type == "object"))' specs/hourly-log-digest/examples/03-anomalie-sure.json
jq -es 'select(length == 1 and (.[0] | type == "object"))' specs/hourly-log-digest/examples/04-invalides.json
jq -es 'select(length == 1 and (.[0] | type == "object"))' specs/hourly-log-digest/examples/05-doublons.json
jq -es 'select(length == 1 and (.[0] | type == "object"))' specs/hourly-log-digest/examples/06-absence.json
jq -es 'select(length == 1 and (.[0] | type == "object"))' specs/hourly-log-digest/examples/07-limites.json
```

Each command MUST exit with code `0`. If a file is empty, unreadable or malformed, or holds more than one root value, the command exits with a non-zero code.

The corpus command checks the common structure, the uniqueness of case identifiers and the presence of the three classes:

```sh
jq -es '
  length == 7
  and all(.[];
    type == "object"
    and (.cases | type == "array" and length > 0)
    and all(.cases[];
      (.id | type == "string" and length > 0)
      and (.input | type == "object")
      and (.input.extracts | type == "array")
      and (.expected | type == "object")
      and (.expected | has("status")
        and has("classification")
        and has("score")
        and has("flags")
        and has("duplicate_count"))
    )
  )
  and ([.[].cases[].id] | length == (unique | length))
  and ([.[].cases[].expected.classification
        | select(. != null)] | unique
       == ["ambigu", "anomalie_sure", "calme"])
' \
  specs/hourly-log-digest/examples/01-calme.json \
  specs/hourly-log-digest/examples/02-ambigu.json \
  specs/hourly-log-digest/examples/03-anomalie-sure.json \
  specs/hourly-log-digest/examples/04-invalides.json \
  specs/hourly-log-digest/examples/05-doublons.json \
  specs/hourly-log-digest/examples/06-absence.json \
  specs/hourly-log-digest/examples/07-limites.json
```

The expected output is `true`, with exit code `0`.

The `jq` checks cover syntax and structure only. The regression tests check that each expected digest is correct. They apply the decision table and the score formula to every `input`, permute extracts and properties, check the deduplication, absence and boundary rules, scan the examples for address-like and credential-like strings, and run the `jq` commands above when `jq` is available:

```sh
python3 -m pytest -q specs/hourly-log-digest/tests
ruff check specs/hourly-log-digest/tests
```

## Design notes

| Risk | Mitigation in v1 |
|---|---|
| Thresholds do not fit real volumes | Coefficients and thresholds are versioned and marked as proposals. Calibration with authorised data is future work. |
| A single error raises a false positive | One isolated error is `ambigu`. `anomalie_sure` requires crossing the threshold. |
| No extract is confused with no activity | `pending` and `missing` are separate from the valid `EMPTY_EXTRACT` case. |
| Retransmissions inflate counts | A stable hourly key, plus structural equality that ignores JSON presentation. |
| Contradictory contents lose information | An explicit `conflict` status, with no implicit arbitration. |
| Time zones or daylight saving time shift results | UTC-only, half-open windows and an explicit evaluation instant. |
| Syntax checks alone are not enough | Every scenario pairs an `input` with a checkable `expected` digest. |
| Producers and consumers drift apart | An explicit version, documented constraints and reference examples. |
| Sensitive data appears in examples | Fictitious identifiers and aggregated counters only, with no raw message or customer data. |

This is a structural change: it introduces a new versioned exchange contract and a logical data model for hourly extracts and their digests. The deliverable is documentation only. It changes no existing contract, production API, persistence schema, license or governance rule, and it requires no migration.
