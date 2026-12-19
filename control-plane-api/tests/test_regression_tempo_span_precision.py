from src.services.tempo_service import _map_spans


def test_regression_tempo_span_precision() -> None:
    spans = [
        {"startTimeUnixNano": 1_000_000, "endTimeUnixNano": 500_000},
        {"startTimeUnixNano": 1_750_000, "endTimeUnixNano": 2_500_000},
    ]

    (first, second), _ = _map_spans({"batches": [{"scopeSpans": [{"spans": spans}]}]})

    assert first.duration_ms == 0.0
    assert second.start_offset_ms == 0.75
    assert second.duration_ms == 0.75
    assert second.start_offset_ms + second.duration_ms == 1.5
