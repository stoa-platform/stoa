from src.events.event_bus import EventBus


def test_regression_sse_type_whitespace() -> None:
    subscriber = EventBus().subscribe(event_types=["deploy-progress", " deploy-success "])

    assert subscriber.accepts("tenant", "deploy-progress")
    assert subscriber.accepts("tenant", "deploy-success")
    assert not subscriber.accepts("tenant", "deploy-failure")
