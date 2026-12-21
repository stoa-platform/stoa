# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import re
import unicodedata
from pathlib import Path

import pytest

HISTORY = '# Demo Script — "Excel + mails -> Portal + 2 clics" (5 min)'
HEADING = "## Storyboard CAB-2578"
COLUMNS = [
    "Début (s)",
    "Fin (s)",
    "Visuel",
    "Action",
    "Narration",
    "Preuve à vérifier",
    "Extrait 60 s",
]


def _read_scenes() -> list[list[str]]:
    document = Path(__file__).with_name("SCRIPT.md").read_text(encoding="utf-8")
    proposal, boundary, _ = document.partition(f"\n{HISTORY}\n")
    assert boundary, "Missing historical script boundary"
    assert proposal.startswith("# CAB-2578 — Proposition de scénario et de storyboard\n")
    heading = f"\n{HEADING}\n"
    assert proposal.count(heading) == 1, "Expected one storyboard section"
    section = proposal.partition(heading)[2]
    table = section.partition("\n## ")[0].strip()
    rows = []
    for line in table.splitlines():
        assert line.startswith("|") and line.endswith("|"), f"Malformed table row: {line}"
        rows.append([cell.strip() for cell in line[1:-1].split("|")])
    assert len(rows) >= 3, "Missing or empty storyboard table"
    header, separator, *scenes = rows
    assert header == COLUMNS, "Unexpected storyboard columns"
    assert len(separator) == len(COLUMNS)
    assert all(re.fullmatch(r":?-{3,}:?", cell) for cell in separator)
    return scenes


def _validate_scenes(scenes: list[list[str]]) -> None:
    previous_end = 0
    excerpt = []
    for index, row in enumerate(scenes, start=1):
        assert len(row) == len(COLUMNS), f"Invalid column count in scene {index}"
        start, end, visual, action, narration, proof, selected = map(str.strip, row)
        assert visual and action and narration, f"Incomplete scene {index}"
        evidence = (
            unicodedata.normalize("NFC", proof)
            .casefold()
            .removeprefix("à revoir avant capture")
            .strip(" —-:.")
        )
        assert evidence and evidence != "à vérifier", f"Missing proof in scene {index}"
        assert selected in {"Oui", "Non"}, f"Invalid excerpt flag in scene {index}"
        assert start.isdecimal() and end.isdecimal(), f"Invalid timing in scene {index}"
        begin, finish = int(start), int(end)
        assert begin == previous_end, f"Timeline discontinuity in scene {index}"
        assert finish > begin, f"Non-positive duration in scene {index}"
        previous_end = finish
        if selected == "Oui":
            excerpt.append((begin, finish))

    assert previous_end == 150, "Storyboard must end at 150 seconds"
    assert len(scenes) == 9, "Expected nine scenes"
    assert len(excerpt) == 4, "Expected four scenes in the excerpt"
    assert excerpt[0][0] == 15 and excerpt[-1][1] == 75
    assert sum(end - start for start, end in excerpt) == 60, "Excerpt must be continuous"


def test_regression_demo_storyboard() -> None:
    script = Path(__file__).with_name("SCRIPT.md")
    original = script.read_bytes()
    scenes = _read_scenes()
    _validate_scenes(scenes)

    gap = [row.copy() for row in scenes]
    gap[1][0] = str(int(gap[1][0]) + 1)
    with pytest.raises(AssertionError, match="Timeline discontinuity in scene 2"):
        _validate_scenes(gap)

    missing_proof = [row.copy() for row in scenes]
    missing_proof[1][COLUMNS.index("Preuve à vérifier")] = ""
    with pytest.raises(AssertionError, match="Missing proof in scene 2"):
        _validate_scenes(missing_proof)

    _validate_scenes(scenes)
    assert script.read_bytes() == original


@pytest.mark.parametrize("form", ["NFC", "NFD"])
@pytest.mark.parametrize("placeholder", ["À vérifier", "À revoir avant capture"])
def test_regression_missing_proof_unicode_normalization(form: str, placeholder: str) -> None:
    scenes = _read_scenes()
    scenes[1][COLUMNS.index("Preuve à vérifier")] = unicodedata.normalize(form, placeholder)
    with pytest.raises(AssertionError, match="Missing proof in scene 2"):
        _validate_scenes(scenes)


def test_storyboard_accepts_concrete_proof() -> None:
    scenes = _read_scenes()
    scenes[1][COLUMNS.index("Preuve à vérifier")] = "Fiche Stocks — 3 lampes L-42 disponibles."
    _validate_scenes(scenes)
