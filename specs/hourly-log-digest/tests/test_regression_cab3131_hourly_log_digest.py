# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for the hourly log digest contract v1 (CAB-3131).

The reference evaluator in this module is a test oracle only. It applies the
rules written in ``README.md`` to every ``input`` of the example corpus and
compares the result with the hand-written ``expected`` digest. It is not a
runtime component and must not be imported by production code.
"""

import itertools
import json
import re
import shutil
import subprocess
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

SPEC_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SPEC_DIR.parents[1]
EXAMPLES_DIR = SPEC_DIR / "examples"
README_PATH = SPEC_DIR / "README.md"

EXAMPLE_FILES = (
    "01-calme.json",
    "02-ambigu.json",
    "03-anomalie-sure.json",
    "04-invalides.json",
    "05-doublons.json",
    "06-absence.json",
    "07-limites.json",
)

SCHEMA_VERSION = 1
MAX_COUNTER = 2_147_483_647
WINDOW_LENGTH = timedelta(seconds=3600)
GRACE_PERIOD = timedelta(seconds=300)

TIMESTAMP_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})Z")
SOURCE_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,128}")
CASE_ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

COUNTER_FIELDS = ("total_count", "warning_count", "error_count", "critical_count")
EXTRACT_FIELDS = frozenset(
    {"schema_version", "source_id", "window_start", "window_end", *COUNTER_FIELDS}
)
CONTEXT_FIELDS = frozenset({"source_id", "window_start", "window_end", "evaluated_at", "extracts"})
OUTPUT_FIELDS = frozenset(
    {
        "schema_version",
        "source_id",
        "window_start",
        "window_end",
        "evaluated_at",
        "status",
        "classification",
        "score",
        "flags",
        "duplicate_count",
    }
)
STATUSES = frozenset({"ok", "pending", "missing", "invalid", "conflict"})
CLASSIFICATIONS = frozenset({"calme", "ambigu", "anomalie_sure"})
CONTENT_FLAGS = frozenset({"EMPTY_EXTRACT", "HAS_WARNINGS", "HAS_ERRORS", "HAS_CRITICAL"})
ALLOWED_FLAGS_BY_STATUS = {
    "ok": CONTENT_FLAGS | {"DUPLICATE_EXTRACT"},
    "conflict": frozenset({"CONFLICTING_EXTRACT", "DUPLICATE_EXTRACT"}),
    "invalid": frozenset({"INVALID_EXTRACT"}),
    "pending": frozenset({"WAITING_FOR_EXTRACT"}),
    "missing": frozenset({"MISSING_EXTRACT"}),
}
REQUIRED_FLAG_BY_STATUS = {
    "conflict": "CONFLICTING_EXTRACT",
    "invalid": "INVALID_EXTRACT",
    "pending": "WAITING_FOR_EXTRACT",
    "missing": "MISSING_EXTRACT",
}
ALL_FLAGS = frozenset().union(*ALLOWED_FLAGS_BY_STATUS.values())

SOURCE_A = "synthetic-service-a"
WINDOW_START = "2026-12-20T10:00:00Z"
WINDOW_END = "2026-12-20T11:00:00Z"


# --------------------------------------------------------------------------
# Corpus loading
# --------------------------------------------------------------------------


def _reject_duplicate_members(pairs):
    names = [name for name, _ in pairs]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValueError(f"duplicate JSON member names: {duplicates}")
    return dict(pairs)


def _reject_constant(name):
    raise ValueError(f"non-standard JSON constant: {name}")


def load_example(name):
    text = (EXAMPLES_DIR / name).read_text(encoding="utf-8")
    return json.loads(
        text,
        object_pairs_hook=_reject_duplicate_members,
        parse_constant=_reject_constant,
    )


CASES = [(name, case) for name in EXAMPLE_FILES for case in load_example(name)["cases"]]
CASE_IDS = [case["id"] for _, case in CASES]
CASE_BY_ID = {case["id"]: case for _, case in CASES}


# --------------------------------------------------------------------------
# Reference evaluator (test oracle)
# --------------------------------------------------------------------------


class InvalidContextError(ValueError):
    """The evaluation context breaks the contract; no digest is produced."""


def parse_timestamp(value):
    """Return an aware UTC datetime, or None when the value is not a v1 timestamp."""
    if not isinstance(value, str):
        return None
    match = TIMESTAMP_RE.fullmatch(value)
    if match is None:
        return None
    try:
        return datetime(*(int(part) for part in match.groups()), tzinfo=UTC)
    except ValueError:
        return None


def window_bounds(start_value, end_value):
    """Return (start, end) for an aligned one-hour window, or None."""
    start = parse_timestamp(start_value)
    end = parse_timestamp(end_value)
    if start is None or end is None:
        return None
    if start.minute != 0 or start.second != 0:
        return None
    if end - start != WINDOW_LENGTH:
        return None
    return start, end


def is_counter(value):
    # `type(...) is int` rejects booleans, which Python treats as integers.
    return type(value) is int and 0 <= value <= MAX_COUNTER


def is_source_id(value):
    return isinstance(value, str) and SOURCE_ID_RE.fullmatch(value) is not None


def is_valid_extract(extract):
    if not isinstance(extract, dict) or set(extract) != EXTRACT_FIELDS:
        return False
    version = extract["schema_version"]
    if type(version) is not int or version != SCHEMA_VERSION:
        return False
    if not is_source_id(extract["source_id"]):
        return False
    if window_bounds(extract["window_start"], extract["window_end"]) is None:
        return False
    if not all(is_counter(extract[field]) for field in COUNTER_FIELDS):
        return False
    severities = extract["warning_count"] + extract["error_count"] + extract["critical_count"]
    return severities <= extract["total_count"]


def validate_context(context):
    """Return (window_end, evaluated_at) or raise InvalidContextError."""
    if not isinstance(context, dict) or set(context) != CONTEXT_FIELDS:
        raise InvalidContextError("context properties do not match the contract")
    if not is_source_id(context["source_id"]):
        raise InvalidContextError("invalid source_id")
    bounds = window_bounds(context["window_start"], context["window_end"])
    if bounds is None:
        raise InvalidContextError("invalid window")
    evaluated_at = parse_timestamp(context["evaluated_at"])
    if evaluated_at is None or evaluated_at < bounds[1]:
        raise InvalidContextError("evaluated_at must be a timestamp >= window_end")
    if not isinstance(context["extracts"], list):
        raise InvalidContextError("extracts must be an array")
    return bounds[1], evaluated_at


def compute_score(warnings, errors, critical):
    return min(100, 10 * min(warnings, 3) + 25 * min(errors, 4) + 100 * min(critical, 1))


def classify(score):
    if 50 <= score <= 100:
        return "anomalie_sure"
    if 10 <= score <= 49:
        return "ambigu"
    if 0 <= score <= 9:
        return "calme"
    raise ValueError(f"score out of range: {score}")


def canonical(extract):
    """Structural identity: independent of property order and whitespace."""
    return json.dumps(extract, sort_keys=True, separators=(",", ":"))


def evaluate(context):
    window_end, evaluated_at = validate_context(context)
    digest = {
        "schema_version": SCHEMA_VERSION,
        "source_id": context["source_id"],
        "window_start": context["window_start"],
        "window_end": context["window_end"],
        "evaluated_at": context["evaluated_at"],
    }

    def finish(status, flags, duplicate_count=0, classification=None, score=None):
        return {
            **digest,
            "status": status,
            "classification": classification,
            "score": score,
            "flags": sorted(set(flags)),
            "duplicate_count": duplicate_count,
        }

    extracts = context["extracts"]
    # Rule 1: validation runs before key matching, on every element.
    if not all(is_valid_extract(extract) for extract in extracts):
        return finish("invalid", ["INVALID_EXTRACT"])

    expected_key = (context["source_id"], context["window_start"], context["window_end"])
    matching = [
        extract
        for extract in extracts
        if (extract["source_id"], extract["window_start"], extract["window_end"]) == expected_key
    ]
    groups = Counter(canonical(extract) for extract in matching)
    duplicate_count = sum(groups.values()) - len(groups)
    flags = ["DUPLICATE_EXTRACT"] if duplicate_count else []

    # Rule 2: distinct contents are never merged, summed or arbitrated.
    if len(groups) > 1:
        return finish("conflict", [*flags, "CONFLICTING_EXTRACT"], duplicate_count)

    # Rules 3 and 4: absence, relative to the explicit evaluation instant.
    if not groups:
        if evaluated_at < window_end + GRACE_PERIOD:
            return finish("pending", ["WAITING_FOR_EXTRACT"])
        return finish("missing", ["MISSING_EXTRACT"])

    # Rules 5 to 7: one retained content, scored once.
    retained = matching[0]
    score = compute_score(
        retained["warning_count"], retained["error_count"], retained["critical_count"]
    )
    if retained["total_count"] == 0:
        flags.append("EMPTY_EXTRACT")
    if retained["warning_count"] > 0:
        flags.append("HAS_WARNINGS")
    if retained["error_count"] > 0:
        flags.append("HAS_ERRORS")
    if retained["critical_count"] > 0:
        flags.append("HAS_CRITICAL")
    return finish("ok", flags, duplicate_count, classify(score), score)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def make_extract(**overrides):
    extract = {
        "schema_version": 1,
        "source_id": SOURCE_A,
        "window_start": WINDOW_START,
        "window_end": WINDOW_END,
        "total_count": 100,
        "warning_count": 0,
        "error_count": 0,
        "critical_count": 0,
    }
    extract.update(overrides)
    return extract


def make_context(extracts, **overrides):
    context = {
        "source_id": SOURCE_A,
        "window_start": WINDOW_START,
        "window_end": WINDOW_END,
        "evaluated_at": "2026-12-20T11:10:00Z",
        "extracts": extracts,
    }
    context.update(overrides)
    return context


def reverse_key_order(value):
    if isinstance(value, dict):
        return {key: reverse_key_order(value[key]) for key in reversed(list(value))}
    if isinstance(value, list):
        return [reverse_key_order(item) for item in value]
    return value


def readme_text():
    return README_PATH.read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# Corpus structure
# --------------------------------------------------------------------------


def test_regression_cab3131_corpus_has_exactly_seven_example_files():
    present = sorted(path.name for path in EXAMPLES_DIR.iterdir())
    assert present == sorted(EXAMPLE_FILES)
    for name in EXAMPLE_FILES:
        document = load_example(name)
        assert isinstance(document, dict), name
        assert set(document) == {"cases"}, name
        assert isinstance(document["cases"], list) and document["cases"], name


def test_regression_cab3131_case_ids_are_unique_across_corpus():
    duplicates = [case_id for case_id, count in Counter(CASE_IDS).items() if count > 1]
    assert duplicates == []


@pytest.mark.parametrize(("file_name", "case"), CASES, ids=CASE_IDS)
def test_regression_cab3131_case_has_required_fields(file_name, case):
    assert set(case) == {"id", "input", "expected"}, file_name
    assert isinstance(case["id"], str) and CASE_ID_RE.fullmatch(case["id"])

    context = case["input"]
    validate_context(context)  # example contexts are always valid

    expected = case["expected"]
    assert set(expected) == OUTPUT_FIELDS
    assert type(expected["schema_version"]) is int and expected["schema_version"] == 1
    for field in ("source_id", "window_start", "window_end", "evaluated_at"):
        assert expected[field] == context[field], field

    status = expected["status"]
    assert status in STATUSES
    if status == "ok":
        assert expected["classification"] in CLASSIFICATIONS
        assert type(expected["score"]) is int and 0 <= expected["score"] <= 100
    else:
        assert expected["classification"] is None
        assert expected["score"] is None

    flags = expected["flags"]
    assert isinstance(flags, list) and all(isinstance(flag, str) for flag in flags)
    assert flags == sorted(set(flags)), "flags must be unique and sorted"
    assert set(flags) <= ALLOWED_FLAGS_BY_STATUS[status]
    if status in REQUIRED_FLAG_BY_STATUS:
        assert REQUIRED_FLAG_BY_STATUS[status] in flags

    duplicate_count = expected["duplicate_count"]
    assert type(duplicate_count) is int and duplicate_count >= 0
    assert ("DUPLICATE_EXTRACT" in flags) == (duplicate_count > 0)
    if status in {"invalid", "pending", "missing"}:
        assert duplicate_count == 0


@pytest.mark.parametrize(("file_name", "case"), CASES, ids=CASE_IDS)
def test_regression_cab3131_expected_digest_follows_decision_table(file_name, case):
    assert evaluate(case["input"]) == case["expected"], file_name


def test_regression_cab3131_corpus_covers_every_class_and_status():
    nominal = {
        "01-calme.json": "calme",
        "02-ambigu.json": "ambigu",
        "03-anomalie-sure.json": "anomalie_sure",
    }
    for file_name, classification in nominal.items():
        cases = load_example(file_name)["cases"]
        for case in cases:
            assert case["expected"]["status"] == "ok", case["id"]
            assert case["expected"]["classification"] == classification, case["id"]

    expected_outputs = [case["expected"] for _, case in CASES]
    assert {out["classification"] for out in expected_outputs} - {None} == CLASSIFICATIONS
    assert {out["status"] for out in expected_outputs} == STATUSES
    assert set().union(*(out["flags"] for out in expected_outputs)) == ALL_FLAGS


# --------------------------------------------------------------------------
# Score and classification
# --------------------------------------------------------------------------

SCORE_REFERENCE_TABLE = [
    # warnings, errors, critical, score, classification
    (0, 0, 0, 0, "calme"),
    (1, 0, 0, 10, "ambigu"),
    (0, 1, 0, 25, "ambigu"),
    (3, 0, 0, 30, "ambigu"),
    (2, 1, 0, 45, "ambigu"),
    (0, 2, 0, 50, "anomalie_sure"),
    (0, 0, 1, 100, "anomalie_sure"),
    (10, 10, 10, 100, "anomalie_sure"),
]


@pytest.mark.parametrize(
    ("warnings", "errors", "critical", "score", "classification"), SCORE_REFERENCE_TABLE
)
def test_regression_cab3131_score_reference_table(
    warnings, errors, critical, score, classification
):
    extract = make_extract(
        total_count=warnings + errors + critical + 5,
        warning_count=warnings,
        error_count=errors,
        critical_count=critical,
    )
    digest = evaluate(make_context([extract]))
    expected_flags = sorted(
        flag
        for flag, count in (
            ("HAS_WARNINGS", warnings),
            ("HAS_ERRORS", errors),
            ("HAS_CRITICAL", critical),
        )
        if count > 0
    )
    assert digest["status"] == "ok"
    assert digest["score"] == score
    assert digest["classification"] == classification
    assert digest["flags"] == expected_flags


def test_regression_cab3131_score_caps_hold_for_all_small_inputs():
    for warnings, errors, critical in itertools.product(range(40), range(8), range(3)):
        score = compute_score(warnings, errors, critical)
        assert 0 <= score <= 100
        if critical:
            assert score == 100
        if errors == 0 and critical == 0:
            assert classify(score) != "anomalie_sure", "warnings alone never reach 50"
    reachable = {compute_score(w, e, c) for w in range(4) for e in range(5) for c in range(2)}
    assert sorted(score for score in reachable if score < 50) == [0, 10, 20, 25, 30, 35, 45]


# --------------------------------------------------------------------------
# Input validation
# --------------------------------------------------------------------------


def _without(field):
    extract = make_extract()
    del extract[field]
    return extract


INVALID_EXTRACT_MUTATIONS = {
    "missing-field": _without("critical_count"),
    "extra-property": make_extract(comment="synthetic"),
    "null-counter": make_extract(error_count=None),
    "string-counter": make_extract(total_count="100"),
    "boolean-counter": make_extract(warning_count=True),
    "negative-counter": make_extract(warning_count=-1),
    "fractional-counter": make_extract(error_count=1.5),
    "integral-float-counter": make_extract(error_count=2.0),
    "counter-above-maximum": make_extract(total_count=MAX_COUNTER + 1),
    "inconsistent-sum": make_extract(
        total_count=3, warning_count=2, error_count=1, critical_count=1
    ),
    "unknown-version": make_extract(schema_version=2),
    "string-version": make_extract(schema_version="1"),
    "boolean-version": make_extract(schema_version=True),
    "empty-source-id": make_extract(source_id=""),
    "source-id-too-long": make_extract(source_id="s" * 129),
    "source-id-with-slash": make_extract(source_id="synthetic/service"),
    "source-id-non-ascii": make_extract(source_id="synthetic-" + chr(0xE9)),
    "source-id-trailing-newline": make_extract(source_id=SOURCE_A + "\n"),
    "calendar-date": make_extract(
        window_start="2026-02-29T10:00:00Z", window_end="2026-02-29T11:00:00Z"
    ),
    "hour-24": make_extract(window_start="2026-12-20T24:00:00Z", window_end="2026-12-21T01:00:00Z"),
    "second-60": make_extract(window_end="2026-12-20T10:59:60Z"),
    "offset-instead-of-z": make_extract(window_start="2026-12-20T10:00:00+00:00"),
    "lowercase-z": make_extract(window_start="2026-12-20T10:00:00z"),
    "fractional-seconds": make_extract(window_start="2026-12-20T10:00:00.000Z"),
    "not-aligned": make_extract(
        window_start="2026-12-20T10:30:00Z", window_end="2026-12-20T11:30:00Z"
    ),
    "inclusive-end": make_extract(window_end="2026-12-20T10:59:59Z"),
    "window-too-long": make_extract(window_end="2026-12-20T11:00:01Z"),
    "not-an-object": [make_extract()],
}


def test_regression_cab3131_valid_extract_baseline_is_accepted():
    assert is_valid_extract(make_extract())
    assert is_valid_extract(make_extract(total_count=0))
    assert is_valid_extract(make_extract(total_count=MAX_COUNTER, error_count=MAX_COUNTER))
    assert is_valid_extract(make_extract(source_id="s" * 128))
    assert is_valid_extract(
        make_extract(window_start="2028-02-29T10:00:00Z", window_end="2028-02-29T11:00:00Z")
    )


@pytest.mark.parametrize(
    "extract", INVALID_EXTRACT_MUTATIONS.values(), ids=INVALID_EXTRACT_MUTATIONS.keys()
)
def test_regression_cab3131_contract_violation_is_rejected(extract):
    assert not is_valid_extract(extract)
    digest = evaluate(make_context([make_extract(), extract]))
    assert digest["status"] == "invalid"
    assert digest["classification"] is None
    assert digest["score"] is None
    assert digest["flags"] == ["INVALID_EXTRACT"]
    assert digest["duplicate_count"] == 0


def test_regression_cab3131_invalid_examples_contain_a_violation():
    for case in load_example("04-invalides.json")["cases"]:
        extracts = case["input"]["extracts"]
        assert not all(is_valid_extract(extract) for extract in extracts), case["id"]
        assert case["expected"]["status"] == "invalid", case["id"]
        assert case["expected"]["flags"] == ["INVALID_EXTRACT"], case["id"]
        assert case["expected"]["duplicate_count"] == 0, case["id"]


@pytest.mark.parametrize(
    "context",
    [
        make_context([], evaluated_at="2026-12-20T10:59:59Z"),
        make_context([], evaluated_at="2026-12-20T11:05"),
        make_context([], window_start="2026-12-20T10:15:00Z"),
        make_context([], window_end="2026-12-20T12:00:00Z"),
        make_context([], source_id="synthetic service"),
        make_context({}),
        {**make_context([]), "comment": "synthetic"},
        {key: value for key, value in make_context([]).items() if key != "extracts"},
    ],
    ids=[
        "evaluated-before-window-end",
        "evaluated-at-bad-format",
        "window-not-aligned",
        "window-too-long",
        "bad-source-id",
        "extracts-not-array",
        "extra-property",
        "missing-extracts",
    ],
)
def test_regression_cab3131_invalid_context_is_rejected_before_classification(context):
    with pytest.raises(InvalidContextError):
        evaluate(context)


# --------------------------------------------------------------------------
# Deduplication and conflicts
# --------------------------------------------------------------------------


def test_regression_cab3131_identical_copies_are_counted_once():
    for case_id, copies in (
        ("duplicate-two-identical-copies", 1),
        ("duplicate-three-identical-copies", 2),
        ("duplicate-reordered-properties", 1),
    ):
        expected = CASE_BY_ID[case_id]["expected"]
        assert expected["status"] == "ok", case_id
        assert expected["classification"] == "ambigu", case_id
        assert expected["score"] == 25, case_id
        assert expected["flags"] == ["DUPLICATE_EXTRACT", "HAS_ERRORS"], case_id
        assert expected["duplicate_count"] == copies, case_id
        assert evaluate(CASE_BY_ID[case_id]["input"]) == expected, case_id


def test_regression_cab3131_reordered_properties_are_identical():
    first, second = CASE_BY_ID["duplicate-reordered-properties"]["input"]["extracts"]
    assert list(first) != list(second), "the example must really reorder properties"
    assert first == second
    assert canonical(first) == canonical(second)


def test_regression_cab3131_conflicts_never_pick_or_sum_contents():
    one_error = make_extract(total_count=900, error_count=1)
    three_errors = make_extract(total_count=900, error_count=3)
    forward = evaluate(make_context([one_error, three_errors]))
    backward = evaluate(make_context([three_errors, one_error]))
    assert forward == backward
    assert forward["status"] == "conflict"
    assert forward["classification"] is None
    assert forward["score"] is None
    assert forward["flags"] == ["CONFLICTING_EXTRACT"]

    with_copy = evaluate(make_context([one_error, three_errors, one_error]))
    assert with_copy["status"] == "conflict"
    assert with_copy["flags"] == ["CONFLICTING_EXTRACT", "DUPLICATE_EXTRACT"]
    assert with_copy["duplicate_count"] == 1

    forward_case = CASE_BY_ID["conflict-distinct-counters"]
    backward_case = CASE_BY_ID["conflict-distinct-counters-reversed-order"]
    assert forward_case["input"]["extracts"] == backward_case["input"]["extracts"][::-1]
    assert forward_case["expected"] == backward_case["expected"]


def test_regression_cab3131_same_content_for_other_key_is_not_a_copy():
    digest = evaluate(
        make_context(
            [
                make_extract(error_count=1),
                make_extract(error_count=1, source_id="synthetic-service-b"),
            ]
        )
    )
    assert digest["status"] == "ok"
    assert digest["duplicate_count"] == 0
    assert digest["flags"] == ["HAS_ERRORS"]


@pytest.mark.parametrize(("file_name", "case"), CASES, ids=CASE_IDS)
def test_regression_cab3131_result_ignores_extract_and_property_order(file_name, case):
    context = case["input"]
    extracts = context["extracts"]
    for permutation in itertools.islice(itertools.permutations(extracts), 120):
        permuted = {**context, "extracts": list(permutation)}
        assert evaluate(permuted) == case["expected"], file_name
        # Property order and whitespace must not matter either.
        reshaped = json.loads(json.dumps(reverse_key_order(permuted), indent=7))
        assert evaluate(reshaped) == case["expected"], file_name


# --------------------------------------------------------------------------
# Missing extract detection
# --------------------------------------------------------------------------

ABSENCE_TIMELINE = [
    ("2026-12-20T11:00:00Z", "pending", "WAITING_FOR_EXTRACT"),
    ("2026-12-20T11:04:59Z", "pending", "WAITING_FOR_EXTRACT"),
    ("2026-12-20T11:05:00Z", "missing", "MISSING_EXTRACT"),
    ("2026-12-20T11:05:01Z", "missing", "MISSING_EXTRACT"),
]

NON_MATCHING_BATCHES = {
    "empty": [],
    "other-source": [make_extract(source_id="synthetic-service-b", error_count=2)],
    "source-differs-by-case": [make_extract(source_id="Synthetic-Service-A")],
    "adjacent-windows": [
        make_extract(window_start="2026-12-20T09:00:00Z", window_end="2026-12-20T10:00:00Z"),
        make_extract(window_start="2026-12-20T11:00:00Z", window_end="2026-12-20T12:00:00Z"),
    ],
}


@pytest.mark.parametrize("extracts", NON_MATCHING_BATCHES.values(), ids=NON_MATCHING_BATCHES.keys())
def test_regression_cab3131_missing_extract_timeline(extracts):
    for evaluated_at, status, flag in ABSENCE_TIMELINE:
        digest = evaluate(make_context(extracts, evaluated_at=evaluated_at))
        assert digest["status"] == status, evaluated_at
        assert digest["classification"] is None, evaluated_at
        assert digest["score"] is None, evaluated_at
        assert digest["flags"] == [flag], evaluated_at
        assert digest["duplicate_count"] == 0, evaluated_at


def test_regression_cab3131_absence_examples_match_timeline():
    for case_id, evaluated_at, status in (
        ("absence-pending-at-window-end", "2026-12-20T11:00:00Z", "pending"),
        ("absence-pending-before-deadline", "2026-12-20T11:04:59Z", "pending"),
        ("absence-missing-at-deadline", "2026-12-20T11:05:00Z", "missing"),
        ("absence-missing-after-deadline", "2026-12-20T11:05:01Z", "missing"),
    ):
        case = CASE_BY_ID[case_id]
        assert case["input"]["window_end"] == "2026-12-20T11:00:00Z", case_id
        assert case["input"]["evaluated_at"] == evaluated_at, case_id
        assert case["input"]["extracts"] == [], case_id
        assert case["expected"]["status"] == status, case_id


def test_regression_cab3131_late_empty_extract_replaces_missing():
    empty = make_extract(total_count=0)
    before = evaluate(make_context([], evaluated_at="2026-12-20T11:05:00Z"))
    after = evaluate(make_context([empty], evaluated_at="2026-12-20T11:30:00Z"))
    assert before["status"] == "missing"
    assert after["status"] == "ok"
    assert after["classification"] == "calme"
    assert after["score"] == 0
    assert after["flags"] == ["EMPTY_EXTRACT"]
    assert CASE_BY_ID["absence-late-arrival-empty-extract"]["expected"]["flags"] == [
        "EMPTY_EXTRACT"
    ]


# --------------------------------------------------------------------------
# Time boundaries
# --------------------------------------------------------------------------


def test_regression_cab3131_boundary_event_belongs_to_next_window_only():
    event = parse_timestamp("2026-12-21T00:00:00Z")
    previous = window_bounds("2026-12-20T23:00:00Z", "2026-12-21T00:00:00Z")
    following = window_bounds("2026-12-21T00:00:00Z", "2026-12-21T01:00:00Z")
    assert previous is not None and following is not None
    assert not previous[0] <= event < previous[1]
    assert following[0] <= event < following[1]
    assert window_bounds("2026-12-31T23:00:00Z", "2027-01-01T00:00:00Z") is not None

    assert CASE_BY_ID["window-end-excluded-previous-window"]["expected"]["status"] == "missing"
    assert CASE_BY_ID["window-end-excluded-next-window"]["expected"]["status"] == "ok"
    assert CASE_BY_ID["midnight-crossing-year-end"]["expected"]["status"] == "ok"
    for case_id in ("window-inclusive-end-rejected", "window-not-aligned-rejected"):
        assert CASE_BY_ID[case_id]["expected"]["status"] == "invalid", case_id


# --------------------------------------------------------------------------
# Synthetic data only
# --------------------------------------------------------------------------

STRUCTURAL_PATTERNS = {
    "ipv4 address": re.compile(r"(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9.])"),
    "email address": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    "url": re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://"),
    "hostname": re.compile(
        r"(?i)\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\."
        r"(?:com|net|org|io|dev|app|cloud|local|internal|lan|corp|example)\b"
    ),
    "private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "json web token": re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    "cloud access key id": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "prefixed api token": re.compile(
        r"\b(?:gh[pousr]_|github_pat_|glpat-|xox[abprs]-|sk-)[A-Za-z0-9_-]{8,}"
    ),
}
EXAMPLE_ONLY_PATTERNS = {
    "ipv6 address": re.compile(r"(?i)(?<![\w:])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}(?![\w:])"),
    "long hex string": re.compile(r"(?i)\b[0-9a-f]{32,}\b"),
    "long base64 string": re.compile(r"[A-Za-z0-9+/]{40,}={0,2}"),
    "credential keyword": re.compile(
        r"(?i)passw(?:or)?d|secret|token|api[_-]?key|credential|authorization|bearer"
    ),
}


def _findings(text, patterns):
    return {
        label: sorted(set(pattern.findall(text)))
        for label, pattern in patterns.items()
        if pattern.search(text)
    }


@pytest.mark.parametrize("file_name", EXAMPLE_FILES)
def test_regression_cab3131_examples_contain_no_sensitive_strings(file_name):
    text = (EXAMPLES_DIR / file_name).read_text(encoding="utf-8")
    assert text.isascii()
    assert _findings(text, {**STRUCTURAL_PATTERNS, **EXAMPLE_ONLY_PATTERNS}) == {}

    for case in load_example(file_name)["cases"]:
        sources = [case["input"]["source_id"]]
        sources += [
            extract["source_id"]
            for extract in case["input"]["extracts"]
            if isinstance(extract, dict) and isinstance(extract.get("source_id"), str)
        ]
        for source in sources:
            assert source.lower().startswith("synthetic"), (case["id"], source)


def test_regression_cab3131_readme_contains_no_sensitive_strings():
    assert _findings(readme_text(), STRUCTURAL_PATTERNS) == {}


def test_regression_cab3131_sensitive_patterns_detect_samples():
    samples = {
        "ipv4 address": "peer 198.51.100.7 answered",
        "ipv6 address": "peer 2001:db8::1 answered",
        "email address": "owner someone@mail.test",
        "url": "see https://host/path",
        "hostname": "node-1.cluster.internal",
        "long hex string": "f" * 40,
        "credential keyword": '"api_key": "x"',
    }
    patterns = {**STRUCTURAL_PATTERNS, **EXAMPLE_ONLY_PATTERNS}
    for label, sample in samples.items():
        assert patterns[label].search(sample), label
    assert not patterns["ipv6 address"].search('"window_start": "2026-12-20T10:00:00Z"')
    assert not patterns["ipv4 address"].search('"total_count": 2147483647')


# --------------------------------------------------------------------------
# Documentation and local jq commands
# --------------------------------------------------------------------------


def test_regression_cab3131_readme_documents_every_case_and_value():
    text = readme_text()
    missing_ids = [case_id for case_id in CASE_IDS if f"`{case_id}`" not in text]
    assert missing_ids == []
    for value in sorted(STATUSES | CLASSIFICATIONS | ALL_FLAGS):
        assert f"`{value}`" in text, value
    for name in EXAMPLE_FILES:
        assert f"examples/{name}" in text, name


def _shell_blocks(text):
    return re.findall(r"```sh\n(.*?)```", text, flags=re.DOTALL)


PER_FILE_COMMAND_RE = re.compile(
    r"^jq -es '(select\(length == 1 and \(\.\[0\] \| type == \"object\"\)\))' "
    r"(specs/hourly-log-digest/examples/[0-9a-z-]+\.json)$",
    flags=re.MULTILINE,
)

requires_jq = pytest.mark.skipif(shutil.which("jq") is None, reason="jq is not installed")


def _run_jq(*args):
    return subprocess.run(
        ["jq", *args], cwd=REPO_ROOT, capture_output=True, text=True, timeout=30, check=False
    )


@requires_jq
@pytest.mark.parametrize("file_name", EXAMPLE_FILES)
def test_regression_cab3131_jq_parses_each_example(file_name):
    assert _run_jq("-e", ".", f"specs/hourly-log-digest/examples/{file_name}").returncode == 0


@requires_jq
def test_regression_cab3131_documented_per_file_commands_succeed():
    commands = PER_FILE_COMMAND_RE.findall(readme_text())
    assert sorted(path.rsplit("/", 1)[1] for _, path in commands) == sorted(EXAMPLE_FILES)
    for program, path in commands:
        result = _run_jq("-es", program, path)
        assert result.returncode == 0, (path, result.stderr)


@requires_jq
def test_regression_cab3131_documented_corpus_command_returns_true():
    blocks = [block for block in _shell_blocks(readme_text()) if "length == 7" in block]
    assert len(blocks) == 1
    block = blocks[0]
    program = block[block.index("'") + 1 : block.rindex("'")]
    paths = re.findall(r"specs/hourly-log-digest/examples/[0-9a-z-]+\.json", block)
    assert sorted(path.rsplit("/", 1)[1] for path in paths) == sorted(EXAMPLE_FILES)
    result = _run_jq("-es", program, *paths)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "true"


@requires_jq
@pytest.mark.parametrize(
    "content",
    ["", "{", '{"cases": []}\n{"cases": []}\n', "[]"],
    ids=["empty", "malformed", "two-roots", "array-root"],
)
def test_regression_cab3131_per_file_command_rejects_bad_documents(tmp_path, content):
    program = 'select(length == 1 and (.[0] | type == "object"))'
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(content, encoding="utf-8")
    assert _run_jq("-es", program, str(bad_file)).returncode != 0
    assert _run_jq("-es", program, str(tmp_path / "absent.json")).returncode != 0
