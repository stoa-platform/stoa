"""Regression coverage for background webhook delivery tasks (CAB-2792)."""

import asyncio
import logging
from uuid import uuid4

import pytest

from src.services import webhook_service


@pytest.mark.parametrize("outcome", ["success", "failure", "cancelled"])
async def test_regression_webhook_background_delivery_lifecycle(outcome: str, caplog: pytest.LogCaptureFixture) -> None:
    webhook_id = uuid4()
    delivery_id = uuid4()
    started = asyncio.Event()
    finish = asyncio.Event()
    failure = RuntimeError("delivery failed")

    async def deliver() -> None:
        started.set()
        await finish.wait()
        if outcome == "failure":
            raise failure

    with caplog.at_level(logging.ERROR, logger=webhook_service.__name__):
        existing_tasks = webhook_service._background_deliveries.copy()
        webhook_service._spawn_delivery(deliver(), webhook_id, delivery_id)
        (task,) = webhook_service._background_deliveries - existing_tasks
        await started.wait()
        assert task in webhook_service._background_deliveries
        assert not task.done()

        if outcome == "cancelled":
            task.cancel()
        else:
            finish.set()
        await asyncio.wait({task})

    assert task not in webhook_service._background_deliveries
    errors = [record for record in caplog.records if record.name == webhook_service.__name__]
    if outcome == "failure":
        (record,) = errors
        assert str(webhook_id) in record.getMessage()
        assert str(delivery_id) in record.getMessage()
        assert record.exc_info is not None
        assert record.exc_info[1] is failure
    else:
        assert errors == []
