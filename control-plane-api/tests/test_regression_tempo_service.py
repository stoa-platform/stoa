"""Regression coverage for Tempo trace summaries (CAB-2835)."""

from src.services.tempo_service import _map_trace_to_summary


def test_regression_cab_2835_maps_timeout_status_from_span_set() -> None:
    trace = {
        "traceID": "timeout-trace",
        "rootServiceName": "stoa-gateway",
        "rootTraceName": "GET /api",
        "startTimeUnixNano": 1712000000000000000,
        "durationMs": 100,
        "spanSets": [
            {
                "matchCount": 1,
                "attributes": [{"key": "http.status_code", "value": {"intValue": 504}}],
            }
        ],
    }

    summary = _map_trace_to_summary(trace)

    assert summary.status_code == 504
    assert summary.status == "timeout"
