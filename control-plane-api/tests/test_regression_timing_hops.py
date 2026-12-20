import httpx

from src.services.diagnostic_service import DiagnosticService


def test_regression_timing_only_preserves_total_hops() -> None:
    response = httpx.Response(200, headers={"X-Stoa-Timing": "gw=5;hops=3"})

    path = DiagnosticService._parse_network_path(response, 100.0)

    assert path is not None
    assert path.total_hops == 3
    assert path.hops == []
