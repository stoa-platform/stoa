# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Replay the synthetic CAB-3133 day offline and check each expected outcome."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

BRANCHES = (
    "NOMINAL",
    "AMBIGU",
    "ANOMALIE",
    "DOUBLON",
    "DOUBLE_ECHEC_FOURNISSEUR",
    "ABSENCE_EN_COURS",
    "ABSENCE_PROLONGEE",
)
REQUIRED = set(BRANCHES) - {"ABSENCE_EN_COURS"}
CLASSIFICATIONS = {"valid": "NOMINAL", "ambiguous": "AMBIGU", "anomaly": "ANOMALIE"}


def require(obj: dict, path: str, *fields: str) -> None:
    if not isinstance(obj, dict):
        raise ValueError(f"[INVALID_FIELD]: {path} doit être un objet")
    for field in fields:
        if field not in obj:
            raise ValueError(f"[MISSING_FIELD]: champ obligatoire manquant '{field}' dans {path}")
    extra = obj.keys() - set(fields)
    if extra:
        raise ValueError(f"[INVALID_FIELD]: champ inattendu dans {path} : {min(extra)!r}")


def validate_input(data: dict, path: str) -> None:
    require(data, path, "has_extract", "extract_id", "classification", "providers")
    providers = data["providers"]
    require(providers, f"{path}.providers", "provider_a", "provider_b")
    for name, status in providers.items():
        if status not in ("ok", "error"):
            raise ValueError(f"[INVALID_FIELD]: {path}.providers.{name} doit valoir ok ou error")

    present = data["has_extract"]
    identifier, label = data["extract_id"], data["classification"]
    if not isinstance(present, bool):
        raise ValueError(f"[INVALID_FIELD]: {path}.has_extract doit être booléen")
    if present:
        if not isinstance(identifier, str) or not identifier.strip():
            raise ValueError(f"[INVALID_FIELD]: {path}.extract_id doit être une chaîne non vide")
        if not isinstance(label, str) or label not in CLASSIFICATIONS:
            raise ValueError(f"[INVALID_FIELD]: {path}.classification inconnue")
    elif identifier is not None or label is not None:
        raise ValueError(f"[INVALID_FIELD]: {path} exige extract_id et classification à null")


def validate_expected(expected: dict, path: str) -> None:
    require(expected, path, "branch", "processed", "absence_streak")
    if expected["branch"] not in BRANCHES:
        raise ValueError(f"[INVALID_FIELD]: {path}.branch inconnue")
    if not isinstance(expected["processed"], bool):
        raise ValueError(f"[INVALID_FIELD]: {path}.processed doit être booléen")
    streak = expected["absence_streak"]
    if type(streak) is not int or streak < 0:
        raise ValueError(f"[INVALID_FIELD]: {path}.absence_streak doit être un entier >= 0")


def load(path: Path) -> tuple[int, list[dict]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"[IO_ERROR]: {exc}") from exc
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"[INVALID_JSON]: JSON invalide ({exc})") from exc

    if not isinstance(data, dict):
        raise ValueError("[INVALID_SCHEMA]: la racine doit être un objet")
    require(data, "racine", "absence_threshold_hours", "hours")
    threshold, hours = data["absence_threshold_hours"], data["hours"]
    if type(threshold) is not int or threshold <= 0:
        raise ValueError(
            "[INVALID_THRESHOLD]: absence_threshold_hours doit être un entier "
            f"strictement positif (reçu {threshold!r})"
        )
    if not isinstance(hours, list):
        raise ValueError("[INVALID_SCHEMA]: hours doit être un tableau")
    count = len(hours)
    if count != 24:
        raise ValueError(
            f"[INVALID_HOUR_COUNT]: hours doit contenir exactement 24 créneaux (reçu {count})"
        )

    seen = set()
    for i, item in enumerate(hours):
        require(item, f"hours[{i}]", "hour", "input", "expected")
        hour = item["hour"]
        if type(hour) is not int:
            raise ValueError(f"[INVALID_FIELD]: hours[{i}].hour doit être un entier")
        if hour in seen:
            raise ValueError(f"[DUPLICATE_HOUR]: heure dupliquée dans hours (hour={hour})")
        seen.add(hour)
        validate_input(item["input"], f"hours[{i}].input")
        validate_expected(item["expected"], f"hours[{i}].expected")
    if [item["hour"] for item in hours] != list(range(24)):
        raise ValueError(
            "[INVALID_HOUR_SEQUENCE]: les créneaux doivent couvrir exactement 0..23 dans l'ordre"
        )
    return threshold, hours


def simulate(inputs: list[dict], threshold: int) -> list[tuple[dict, int]]:
    seen_ids = set()
    streak = 0
    results = []
    for data in inputs:
        failures = sum(status == "error" for status in data["providers"].values())
        if failures == 2:
            branch = "DOUBLE_ECHEC_FOURNISSEUR"
        elif not data["has_extract"]:
            streak += 1
            branch = "ABSENCE_PROLONGEE" if streak >= threshold else "ABSENCE_EN_COURS"
        else:
            streak = 0
            identifier = data["extract_id"]
            label = data["classification"]
            branch = "DOUBLON" if identifier in seen_ids else CLASSIFICATIONS[label]
            if branch == "NOMINAL":
                seen_ids.add(identifier)
        actual = {"branch": branch, "processed": branch == "NOMINAL", "absence_streak": streak}
        results.append((actual, failures))
    return results


def describe(result: dict, separator: str) -> str:
    fields = (
        f"branch={result['branch']}",
        f"processed={str(result['processed']).lower()}",
        f"absence_streak={result['absence_streak']}",
    )
    return separator.join(fields)


def compare(hours: list[dict], results: list[tuple[dict, int]]) -> int:
    counts = Counter(actual["branch"] for actual, _ in results)
    missing = REQUIRED - counts.keys()
    if missing:
        raise ValueError(
            "[MISSING_BRANCH]: branche(s) obligatoire(s) non couverte(s) : "
            + ", ".join(sorted(missing))
        )

    failed = 0
    for item, (actual, failures) in zip(hours, results, strict=True):
        expected = item["expected"]
        if actual == expected:
            message = f"PASS {describe(actual, ' ')}"
        else:
            failed += 1
            message = f"FAIL expected({describe(expected, ', ')}) actual({describe(actual, ', ')})"
        print(f"H{item['hour']:02d} {message} provider_failures={failures}")
    print(f"SUMMARY passed={len(hours) - failed} failed={failed} total={len(hours)}")
    for branch in BRANCHES:
        print(f"COUNT {branch}={counts[branch]}")
    return int(failed > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        threshold, hours = load(args.fixture)
        return compare(hours, simulate([item["input"] for item in hours], threshold))
    except ValueError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
