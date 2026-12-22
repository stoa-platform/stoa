"""CAB-2561: an offline transfer proof checked by the isolated CLI and the real ASGI route."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from scripts import transfer_audit_proof as proof

from src.services.transfer_audit import GENESIS_PREV_HASH, compute_event_hash, load_events

VERIFY = "/v1/audit/transfers/verify"
NOW = datetime(2026, 12, 21, 12, tzinfo=UTC)


def _synced() -> dict[str, Any]:
    return {"synchronized": True, "probe": "fixture", "checked_at_utc": NOW.isoformat()}


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Any]]:
    directory = tmp_path_factory.mktemp("proof")
    return directory, proof.run_transfer_audit_proof(directory, clock=lambda: NOW, probe=_synced)


def _request(directory: Path, report: dict[str, Any]) -> dict[str, Any]:
    return {
        "events": load_events(directory / "transfer.jsonl"),
        "expected_head_hash": report["head_hash"],
        "expected_clock_source": report["clock_source"],
    }


class TestRegressionCAB2561TransferAuditProof:
    def test_regression_cab2561_export(self, demo: tuple[Path, dict[str, Any]]) -> None:
        directory, report = demo
        assert report["proof_valid"] is report["clock_sync_verified"] is True
        assert report["clock_source"] == "ntp-utc"
        events = load_events(directory / "transfer.jsonl")
        assert len(events) == report["event_count"] == 6
        assert [e["event_type"] for e in events] == ["deposit", "scan", "verdict", "quarantine", "approval", "release"]
        assert events[-1]["payload"]["mode"] == "pull"
        assert len({e["file_sha256"] for e in events}) == 1
        previous = GENESIS_PREV_HASH
        for seq, event in enumerate(events, 1):
            assert event["seq"] == seq
            assert event["transfer_id"] == report["transfer_id"]
            assert event["clock_source"] == "ntp-utc"
            assert datetime.fromisoformat(event["timestamp_utc"]) == NOW
            assert event["prev_hash"] == previous
            previous = compute_event_hash(event)
            assert event["event_hash"] == previous
        assert report["head_hash"] == previous
        valid = report["scenarios"]["transfer"]
        assert valid["exit_code"] == 0
        assert valid["output"].startswith("valid: 6 event(s)")
        assert previous in valid["output"] and "ntp-utc" in valid["output"]

    @pytest.mark.parametrize(
        ("name", "diagnostic", "broken_at_seq"),
        [
            ("edited", "event #4 (seq 5): event_hash_mismatch", 5),
            ("rehashed", "event #5 (seq 6): prev_hash_mismatch", 6),
            ("terminal", "chain: head_hash_mismatch", None),
            ("truncated", "chain: head_hash_mismatch", None),
            ("rewritten", "chain: head_hash_mismatch", None),
            ("source", "event #4 (seq 5): clock_source_mismatch", 5),
            ("timestamp", "event #4 (seq 5): invalid_timestamp", 5),
        ],
    )
    def test_regression_cab2561_tamper(
        self,
        demo: tuple[Path, dict[str, Any]],
        app_with_cpi_admin: FastAPI,
        name: str,
        diagnostic: str,
        broken_at_seq: int | None,
    ) -> None:
        directory, report = demo
        result = report["scenarios"][name]
        assert result["exit_code"] == 1
        assert diagnostic in result["output"]
        body = _request(directory, report)
        events = load_events(directory / f"{name}.jsonl")
        if name in {"source", "timestamp"}:
            body["expected_head_hash"] = events[-1]["event_hash"]
        body["events"] = events
        with TestClient(app_with_cpi_admin) as client:
            response = client.post(VERIFY, json=body)
        assert response.status_code == 200
        verdict = response.json()
        assert verdict["valid"] is False
        assert verdict["broken_at_seq"] == broken_at_seq
        assert verdict["head_hash"] is verdict["transfer_id"] is None
        assert verdict["clock_sources"] == []
        assert verdict["error"].startswith(diagnostic)
        assert "more issue" not in verdict["error"]
        assert events[4]["payload"]["approver"] not in response.text

    @pytest.mark.parametrize("role", ["cpi_admin", "tenant_admin", "viewer"])
    def test_regression_cab2561_access(
        self, demo: tuple[Path, dict[str, Any]], request: pytest.FixtureRequest, role: str
    ) -> None:
        directory, report = demo
        body = _request(directory, report)
        with TestClient(request.getfixturevalue(f"app_with_{role}")) as client:
            response = client.post(VERIFY, json=body)
            if role == "viewer":
                assert response.status_code == 403
                return
            assert response.status_code == 200
            assert response.json() == {
                "valid": True,
                "event_count": 6,
                "transfer_id": report["transfer_id"],
                "head_hash": report["head_hash"],
                "clock_sources": ["ntp-utc"],
                "error": None,
                "broken_at_seq": None,
            }
            del body["expected_clock_source"]
            assert client.post(VERIFY, json=body).json() == response.json()

    def test_regression_cab2561_bounds(self, app_with_cpi_admin: FastAPI, demo: tuple[Path, dict[str, Any]]) -> None:
        body = _request(*demo)
        with TestClient(app_with_cpi_admin) as client:
            for source in ("", " \t", "x" * 129):
                response = client.post(VERIFY, json={**body, "expected_clock_source": source})
                assert response.status_code == 422
                assert response.json()["detail"][0]["loc"] == ["expected_clock_source"]
            limit = client.post(VERIFY, json={**body, "expected_clock_source": "x" * 128})
            assert limit.status_code == 200 and "clock_source_mismatch" in limit.json()["error"]
            assert client.post(VERIFY, json={**body, "events": [{}] * 1001}).status_code == 422
            assert client.post(VERIFY, content=b"x" * (1024**2 + 1)).status_code == 413

    def test_regression_cab2561_clock_real(self, tmp_path: Path, app_with_tenant_admin: FastAPI) -> None:
        process = subprocess.run(  # noqa: S603
            [sys.executable, "-I", "-B", proof.__file__, "--output-dir", str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        report = json.loads(process.stdout)
        sync = report["clock_sync"]
        assert sync["attempts"]
        assert datetime.fromisoformat(sync["checked_at_utc"]).utcoffset() == timedelta(0)
        if os.getenv("GITHUB_ACTIONS") == "true" and sys.platform == "linux":
            assert sync["synchronized"], sync
        if not sync["synchronized"]:
            assert process.returncode == 1
            assert report["proof_valid"] is False
            assert not (tmp_path / "transfer.jsonl").exists()
            return
        assert process.returncode == 0 and report["proof_valid"]
        assert sync["probe"] in sync["attempts"] and sync["metrics"]
        body = _request(tmp_path, report)
        for event in body["events"]:
            instant = datetime.fromisoformat(event["timestamp_utc"])
            assert instant.utcoffset() == timedelta(0)
            assert datetime.fromisoformat(report["started_at_utc"]) <= instant
            assert instant <= datetime.fromisoformat(report["finished_at_utc"])
        with TestClient(app_with_tenant_admin) as client:
            verdict = client.post(VERIFY, json=body).json()
        assert verdict["valid"] and verdict["clock_sources"] == ["ntp-utc"]
        assert verdict["broken_at_seq"] is None

    def test_regression_cab2561_clock_unverified(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        def unknown(**kwargs: Any) -> dict[str, Any]:
            return {"synchronized": False}

        monkeypatch.setattr(proof, "probe_clock_sync", unknown)
        args = ["--output-dir", str(tmp_path)]
        assert proof.main(args) == 1
        closed = json.loads(capsys.readouterr().out)
        assert closed["proof_valid"] is False and closed["clock_source"] is None
        assert not (tmp_path / "transfer.jsonl").exists()
        assert proof.main([*args, "--allow-unverified-clock"]) == 0
        diagnostic = json.loads(capsys.readouterr().out)
        assert diagnostic["proof_valid"] is diagnostic["clock_sync_verified"] is False
        assert diagnostic["clock_sync"]["synchronized"] is False
        assert diagnostic["clock_source"] == "system-utc"
        assert {e["clock_source"] for e in load_events(tmp_path / "transfer.jsonl")} == {"system-utc"}

    def test_regression_cab2561_clock_outside_window(self, tmp_path: Path) -> None:
        times = iter([NOW, NOW + timedelta(hours=1), *([NOW] * 6)])
        report = proof.run_transfer_audit_proof(tmp_path, clock=lambda: next(times), probe=_synced)
        assert report["proof_valid"] is report["timestamps_valid"] is False

    @pytest.mark.parametrize(
        ("name", "output", "expected"),
        [
            (
                "chronyc",
                "Reference ID : 1234ABCD (clock)\nStratum : 3\nLast offset : -0.003 seconds\nLeap status : Normal",
                {"stratum": 3, "reference_id": "1234ABCD", "offset_seconds": -0.003, "leap_status": "Normal"},
            ),
            ("timedatectl", "NTP=yes\nNTPSynchronized=yes", {"ntp": "yes", "ntp_synchronized": "yes"}),
            (
                "ntpstat",
                "synchronised to NTP server (local) at stratum 2",
                {"stratum": 2, "reference_id": "NTP server (local)"},
            ),
        ],
    )
    def test_regression_cab2561_clock_commands(self, name: str, output: str, expected: dict[str, Any]) -> None:
        def command(candidate: str) -> str:
            if candidate != name:
                raise FileNotFoundError(candidate)
            return output

        result = proof.probe_clock_sync(clock=lambda: NOW, command=command)
        assert result["synchronized"] is True
        assert result["probe"] == name
        assert result["metrics"] == expected
        assert result["checked_at_utc"] == NOW.isoformat()

    @pytest.mark.parametrize(
        "output",
        [
            "Reference ID : 1234ABCD\nStratum : 3\nLeap status : Not synchronised",
            "Reference ID : 7F7F0101\nStratum : 1\nLeap status : Normal",
            "NTP=yes\nNTPSynchronized=no",
            "NTP=yes",
            "unsynchronised",
            "synchronised to NTP server (local) at stratum 16",
        ],
    )
    def test_regression_cab2561_clock_negative(self, output: str) -> None:
        def unavailable(name: str) -> dict[str, Any]:
            raise PermissionError(name)

        result = proof.probe_clock_sync(command=lambda _: output, kernel=unavailable)
        assert result["synchronized"] is False

    def test_regression_cab2561_ntpstat_unsynced_stops_proof(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sys, "platform", "darwin")
        kernel = Mock(return_value={"state": 0, "status": 0})

        def command(name: str) -> str:
            if name != "ntpstat":
                raise FileNotFoundError(name)
            raise subprocess.CalledProcessError(1, name)

        sync = proof.probe_clock_sync(command=command, kernel=kernel)
        report = proof.run_transfer_audit_proof(tmp_path, probe=lambda: sync)
        assert report["proof_valid"] is report["clock_sync_verified"] is False
        assert sync["probe"] == "ntpstat"
        assert sync["metrics"] == {"exit_code": 1}
        assert sync["attempts"] == ["chronyc", "timedatectl", "ntpstat"]
        kernel.assert_not_called()
        assert not (tmp_path / "transfer.jsonl").exists()

    @pytest.mark.parametrize(
        "error",
        [subprocess.CalledProcessError(2, "ntpstat"), FileNotFoundError(), subprocess.TimeoutExpired("ntpstat", 3)],
    )
    def test_regression_cab2561_ntpstat_unavailable(self, monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
        monkeypatch.setattr(sys, "platform", "darwin")

        def command(name: str) -> str:
            if name == "ntpstat":
                raise error
            raise subprocess.CalledProcessError(1, name)

        sync = proof.probe_clock_sync(command=command, kernel=lambda _: {"state": 0, "status": 0})
        assert sync["probe"] == "ntp_adjtime"
        assert sync["synchronized"] is True

    @pytest.mark.parametrize(
        ("state", "flags", "synced"), [(0, 1, True), (5, 0, False), (0, 64, False), (-1, 0, False)]
    )
    def test_regression_cab2561_clock_kernel(
        self, monkeypatch: pytest.MonkeyPatch, state: int, flags: int, synced: bool
    ) -> None:
        monkeypatch.setattr(sys, "platform", "linux")

        def command(name: str) -> str:
            if name == "chronyc":
                raise subprocess.TimeoutExpired(name, 3)
            if name == "timedatectl":
                raise PermissionError(name)
            return "unknown"

        metrics = {"state": state, "status": flags, "maxerror_us": 100, "esterror_us": 20}
        result = proof.probe_clock_sync(command=command, kernel=lambda _: metrics)
        assert result["attempts"] == ["chronyc", "timedatectl", "ntpstat", "adjtimex"]
        assert result["probe"] == "adjtimex"
        assert result["metrics"] == metrics
        assert result["synchronized"] is synced

    def test_regression_cab2561_runbook(self) -> None:
        runbook = Path(__file__).resolve().parents[2] / "docs/runbooks/transfer-audit-proof.md"
        text = runbook.read_text(encoding="utf-8")
        for term in (
            "--expected-head-hash",
            "--expected-clock-source",
            "POST /v1/audit/transfers/verify",
            "ntp-utc",
            "system-utc",
            "--allow-unverified-clock",
            "fail-closed",
            "chronyc",
            "timedatectl",
            "ntpstat",
            "adjtimex",
            "ntp_adjtime",
            "RFC 3161",
            "CAB-3224",
        ):
            assert term in text
