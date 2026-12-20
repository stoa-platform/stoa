# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
from pathlib import Path
from runpy import run_path
from unittest.mock import Mock, patch

import httpx
import pytest

MARK = "SYNTHETIC"


@pytest.mark.parametrize("failure", [httpx.Response(502, text=MARK), RuntimeError(MARK)])
def test_regression_cab_3107_diagnostics(failure, capsys, caplog, monkeypatch):
    scripts = Path(__file__).parents[1]
    mtls = run_path(str(scripts / "demo/seed-mtls-demo.py"))
    rpo = run_path(str(scripts / "demo/seed-rpo-demo.py"))
    demo = run_path(str(scripts / "seed-demo-data.py"))
    arena = run_path(str(scripts / "traffic/gateway-arena.py"))
    monkeypatch.setattr(Path, "glob", lambda *_: [Path("client-001.pem")])
    monkeypatch.setattr(Path, "read_text", lambda *_: MARK)
    with patch("httpx.post", side_effect=[failure]), patch("requests.put", side_effect=[failure]):
        result = mtls["seed_consumers"](MARK)
        assert (result["success"], result["failed"]) == (0, 1)
        arena["MetricStore"]().push(MARK)
    client = Mock()
    count = len(rpo["RPO_TENANTS"])
    ok = httpx.Response(201, json={"id": MARK, "api_key": MARK, "message": MARK})
    client.post.side_effect = [failure] * (count + 1) + [ok] * 3
    tenants = rpo["seed_tenants"](client)
    assert list(tenants.values()) == [False] * count
    rpo["print_summary"]({}, tenants, {})
    assert not demo["ensure_tenant"](client)
    assert demo["trigger_catalog_sync"](client)
    subs = demo["seed_subscriptions"](client, {"oasis-mobile": MARK})
    assert subs == {"oasis-mobile:petstore": "created"}
    demo["print_summary"]({MARK: True}, 1, {}, {}, {MARK: MARK}, subs, {"errors": 2})
    out, err = capsys.readouterr()
    assert MARK[:8] not in out + err + caplog.text
    assert "2 errors" in out and f"0/{count} OK" in out
    if isinstance(failure, httpx.Response):
        assert out.count("502") == count + 2 and "502" in caplog.text
