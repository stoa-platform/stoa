# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from datetime import datetime

from src.services.loki_client import LokiClient


def test_regression_loki_entries_skip_non_numeric_timestamp() -> None:
    values = [["2000000000", "first"], ["bad", "skip"], ["1000000000", "last"]]
    data = {"result": [{"stream": {"job": "api"}, "values": values}]}

    entries = LokiClient()._extract_log_entries(data)

    assert [entry["raw"] for entry in entries] == ["first", "last"]


def test_regression_loki_entries_continue_after_incomplete_pair() -> None:
    data = {
        "result": [
            {"stream": {"job": "api"}, "values": [["1000000000", "first"], ["2000000000"]]},
            {"stream": {"job": "gateway"}, "values": [["3000000000", "next"]]},
        ]
    }

    entries = LokiClient()._extract_log_entries(data)

    assert [(entry["raw"], entry["labels"]) for entry in entries] == [
        ("first", {"job": "api"}),
        ("next", {"job": "gateway"}),
    ]


def test_regression_loki_entries_preserve_valid_entry() -> None:
    data = {"result": [{"stream": {"job": "api"}, "values": [["1500000000", "hello"]]}]}

    assert LokiClient()._extract_log_entries(data) == [
        {"timestamp": datetime.utcfromtimestamp(1.5), "raw": "hello", "labels": {"job": "api"}}
    ]


def test_regression_loki_entries_all_invalid() -> None:
    data = {"result": [{"values": [["bad", "skip"], ["1000000000"], None]}]}

    assert LokiClient()._extract_log_entries(data) == []


def _assert_skips_stream(stream: object) -> None:
    first = {"values": [["2000000000", "first"]]}
    last = {"values": [["1000000000", "last"]]}

    entries = LokiClient()._extract_log_entries({"result": [first, stream, last]})

    assert [entry["raw"] for entry in entries] == ["first", "last"]


def test_regression_loki_entries_skip_null_stream() -> None:
    _assert_skips_stream(None)


def test_regression_loki_entries_skip_null_values() -> None:
    _assert_skips_stream({"values": None})


def test_regression_loki_entries_skip_non_sequence_pairs() -> None:
    values = [["2000000000", "first"], "12", {3: 4, 5: 6}, ("1000000000", "last")]

    entries = LokiClient()._extract_log_entries({"result": [{"values": values}]})

    assert [entry["raw"] for entry in entries] == ["first", "last"]
