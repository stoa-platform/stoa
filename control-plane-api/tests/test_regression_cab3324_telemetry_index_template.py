"""The local installation declares the fields of gateway log indexes before any entry."""

import json
import re
import shlex
import subprocess
from fnmatch import fnmatch
from pathlib import Path

import pytest

from src.opensearch.log_writer import LogWriter
from src.services.telemetry_collector import TelemetryCollector
from src.tenant_id import MAX_TENANT_ID_LENGTH

SCRIPT = Path(__file__).parents[2] / "deploy/docker-compose/init/init-opensearch.sh"


def _template() -> dict:
    found = re.search(r"_index_template/stoa-gw\" .*?-d '(\{.*?\n\})'", SCRIPT.read_text(), re.DOTALL)
    assert found, "no index template for gateway logs"
    return json.loads(found[1])


def _write(**entry) -> tuple[str, dict]:
    action, document = LogWriter._build_bulk_body([TelemetryCollector._normalize(entry)]).splitlines()
    return json.loads(action)["index"]["_index"], json.loads(document)


@pytest.mark.parametrize("tenant_id", ["acme-corp", "Acme", "", None])
def test_regression_cab3324_every_gateway_log_index_uses_the_template(tenant_id) -> None:
    index, document = _write(gateway_type="kong", tenant_id=tenant_id)
    assert any(fnmatch(index, pattern) for pattern in _template()["index_patterns"])
    # A field left out would get a guessed type from its first value.
    assert set(document) == set(_template()["template"]["mappings"]["properties"])


def test_regression_cab3324_identifiers_are_compared_exactly() -> None:
    fields = _template()["template"]["mappings"]["properties"]
    assert {name: fields[name]["type"] for name in ("tenant_id", "gateway_type", "gateway_id")} == {
        "tenant_id": "keyword",
        "gateway_type": "keyword",
        "gateway_id": "keyword",
    }


def test_regression_cab3324_a_very_long_value_does_not_refuse_the_entry() -> None:
    fields = _template()["template"]["mappings"]["properties"]
    limits = [field["ignore_above"] for field in fields.values() if field["type"] == "keyword"]
    # OpenSearch refuses an entry with a term over 32766 bytes, and a character takes up to 4 bytes.
    assert all(MAX_TENANT_ID_LENGTH <= limit <= 32766 // 4 for limit in limits)


def test_regression_cab3324_an_out_of_range_number_does_not_refuse_the_entry() -> None:
    fields = _template()["template"]["mappings"]["properties"]
    # The API accepts any integer as a status and any number as a latency.
    assert fields["status"] == {"type": "long", "ignore_malformed": True}
    assert fields["latency_ms"] == {"type": "float", "ignore_malformed": True}


def test_regression_cab3324_installation_stops_without_the_template(tmp_path) -> None:
    calls = tmp_path / "calls made"
    curl = f'#!/bin/sh\necho "$*" | head -1 >> {shlex.quote(str(calls))}\ncase "$*" in -sf*_index_template/stoa-gw*) exit 22;; esac\n'
    for name, body in {"curl": curl, "sleep": "#!/bin/sh\n"}.items():
        (tmp_path / name).write_text(body)
        (tmp_path / name).chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "OPENSEARCH_ADMIN_PASSWORD": "sample"}
    done = subprocess.run(  # noqa: S603 - fixed script of this repository
        ["/bin/sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 22, done.stdout[-400:]
    assert "_index_template/stoa-gw" in calls.read_text().splitlines()[-1]
