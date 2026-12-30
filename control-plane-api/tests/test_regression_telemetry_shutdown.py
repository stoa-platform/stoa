"""Check the shutdown boundary with the normal writer and an in-memory bulk receiver."""

import asyncio
import json

import pytest

from src.opensearch import log_writer
from src.opensearch.log_writer import MAX_FAILURES, LogWriter


class Receiver:
    def __init__(self, mode: str = "success") -> None:
        self.mode = mode
        self.batches: list[list[int]] = []
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def bulk(self, body: str) -> dict:
        batch = [json.loads(line)["sequence"] for line in body.splitlines()[1::2]]
        self.batches.append(batch)
        self.started.set()
        if self.mode == "hold":
            await self.release.wait()
        if self.mode == "slow":
            await asyncio.sleep(0.08)
        if len(self.batches) == 2:
            if self.mode == "error":
                raise ConnectionError("private-marker")
            if self.mode == "incomplete":
                return {"errors": True, "items": [{"index": {"status": 201}}, {"index": {"status": 429}}]}
            if self.mode == "partial":
                return {
                    "errors": True,
                    "items": [
                        {"index": {"status": 503, "error": {}}} if i < 3 else {"index": {"status": 201}}
                        for i in range(len(batch))
                    ],
                }
        return {"errors": False}


def buffered(receiver: Receiver) -> LogWriter:
    writer = LogWriter(receiver)
    # Start with exactly 1,200 pending. add() normally flushes one batch at 500.
    writer._buffer = [{"sequence": n} for n in range(1200)]
    return writer


async def test_regression_telemetry_shutdown_all_batches(caplog: pytest.LogCaptureFixture) -> None:
    receiver = Receiver()
    writer = buffered(receiver)
    await writer.start()
    await writer.stop()
    assert [len(batch) for batch in receiver.batches] == [500, 500, 200]
    assert [n for batch in receiver.batches for n in batch] == list(range(1200))
    assert writer.buffer_count() == 0
    assert "shutdown dropped" not in caplog.text


@pytest.mark.parametrize(("mode", "lost"), [("error", 700), ("partial", 203), ("incomplete", 699)])
async def test_regression_telemetry_shutdown_failure(mode: str, lost: int, caplog: pytest.LogCaptureFixture) -> None:
    receiver = Receiver(mode)
    writer = buffered(receiver)
    async with asyncio.timeout(1):
        await writer.stop()
    assert len(receiver.batches) == 2
    assert writer.buffer_count() == 0
    assert f"LogWriter shutdown dropped {lost} unconfirmed entries" in caplog.messages
    assert "private-marker" not in caplog.text


async def test_regression_telemetry_shutdown_total_deadline(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(log_writer, "SHUTDOWN_TIMEOUT", 0.13, raising=False)
    receiver = Receiver("slow")
    writer = buffered(receiver)
    async with asyncio.timeout(0.5):
        await writer.stop()
    assert len(receiver.batches) == 2
    assert "LogWriter shutdown dropped 700 unconfirmed entries" in caplog.messages
    assert writer.buffer_count() == 0


async def test_regression_telemetry_shutdown_busy(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(log_writer, "SHUTDOWN_TIMEOUT", 0.05, raising=False)
    receiver = Receiver("hold")
    writer = buffered(receiver)
    pending = asyncio.create_task(writer.flush())
    try:
        async with asyncio.timeout(0.5):
            await receiver.started.wait()
            await writer.stop()
        assert "LogWriter shutdown dropped 1200 unconfirmed entries" in caplog.messages
        assert writer.buffer_count() == 0
    finally:
        receiver.release.set()
        await pending


async def test_regression_telemetry_shutdown_circuit(caplog: pytest.LogCaptureFixture) -> None:
    receiver = Receiver()
    writer = buffered(receiver)
    writer._circuit_open = True
    writer._consecutive_failures = MAX_FAILURES
    writer._circuit_opened_at = asyncio.get_running_loop().time()
    await writer.stop()
    assert not receiver.batches
    assert "LogWriter shutdown dropped 1200 unconfirmed entries" in caplog.messages


async def test_regression_telemetry_shutdown_inflight(caplog: pytest.LogCaptureFixture) -> None:
    receiver = Receiver("hold")
    writer = buffered(receiver)
    pending = asyncio.create_task(writer.flush())
    async with asyncio.timeout(1):
        await receiver.started.wait()
        stopping = asyncio.create_task(writer.stop())
        await asyncio.sleep(0)
        receiver.release.set()
        await pending
        await stopping
    assert [len(batch) for batch in receiver.batches] == [500, 500, 200]
    assert not await writer.add([{"sequence": 1200}])
    assert "shutdown dropped" not in caplog.text
