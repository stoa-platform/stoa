"""Regression coverage for transaction span status filters (CAB-2899)."""

from unittest.mock import AsyncMock, Mock

from src.services.monitoring_service import MonitoringService

HTTP_STATUS_FIELD = "span.attributes.http@status_code"
ERROR_CLAUSES = (
    {"range": {HTTP_STATUS_FIELD: {"gte": 400}}},
    {"term": {"traceGroupFields.statusCode": 2}},
)


async def _status_filters(*, status: str, status_code: int | None = None) -> list[dict]:
    search = AsyncMock(return_value={"hits": {"hits": []}})
    service = MonitoringService(Mock(search=search))

    await service.list_transactions_from_spans(status=status, status_code=status_code)

    search.assert_awaited_once()
    kwargs = search.await_args.kwargs
    assert kwargs["index"] == "otel-v1-apm-span-*"
    filters = kwargs["body"]["query"]["bool"]["filter"]
    return [
        clause
        for clause in filters
        if "startTime" not in clause.get("range", {}) and "name" not in clause.get("terms", {})
    ]


async def test_regression_cab_2899_exact_status_code_overrides_error_category() -> None:
    filters = await _status_filters(status="error", status_code=201)

    assert filters == [{"term": {HTTP_STATUS_FIELD: 201}}]


async def test_regression_cab_2899_error_matches_http_or_trace_error() -> None:
    [error_filter] = await _status_filters(status="error")

    error = error_filter["bool"]
    assert error.keys() == {"should", "minimum_should_match"}
    assert error["minimum_should_match"] == 1
    assert len(error["should"]) == len(ERROR_CLAUSES)
    assert all(clause in error["should"] for clause in ERROR_CLAUSES)


async def test_regression_cab_2899_success_excludes_http_and_trace_errors() -> None:
    [success_filter] = await _status_filters(status="success")

    success = success_filter["bool"]
    assert success.keys() == {"must_not"}
    assert len(success["must_not"]) == len(ERROR_CLAUSES)
    assert all(clause in success["must_not"] for clause in ERROR_CLAUSES)


async def test_regression_cab_2899_timeout_matches_only_gateway_timeout() -> None:
    filters = await _status_filters(status="timeout")

    assert filters == [{"term": {HTTP_STATUS_FIELD: 504}}]


async def test_empty_route_result_keeps_opensearch_as_the_source() -> None:
    service = MonitoringService(Mock(search=AsyncMock(return_value={"hits": {"hits": []}})))

    assert await service.list_transactions_from_spans(route="/absent", tenant_id="demo") == []
    assert await service.list_transactions_from_spans(tenant_id="demo") is None


async def test_failed_route_search_does_not_claim_an_empty_result() -> None:
    service = MonitoringService(Mock(search=AsyncMock(side_effect=TimeoutError)))

    assert await service.list_transactions_from_spans(route="/absent", tenant_id="demo") is None
