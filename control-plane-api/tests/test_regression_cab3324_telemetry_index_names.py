"""A telemetry entry cannot choose an arbitrary index name."""

import json

import pytest

from src.models.gateway_instance import GatewayType
from src.opensearch.log_writer import LogWriter
from src.services.telemetry_collector import TelemetryCollector

HOSTILE = ["", "acme,other", "*", "../x", "a b", "acme\n", 'acme"', "acme:1", "a" * 129, None, 7]


def _write(**entry) -> tuple[str, dict]:
    """Return the index name and the stored document for one entry."""
    normalized = TelemetryCollector._normalize({"timestamp": "2026-12-30T08:00:00+00:00", **entry})
    action, document = LogWriter._build_bulk_body([normalized]).splitlines()
    return json.loads(action)["index"]["_index"], json.loads(document)


@pytest.mark.parametrize("tenant_id", [*HOSTILE, "Acme"])
def test_regression_cab3324_unusable_tenant_goes_to_the_platform_index(tenant_id) -> None:
    index, document = _write(gateway_type="kong", tenant_id=tenant_id)
    assert index == "stoa-gw-kong-platform-2026.12.30"
    # Every tenant may read "platform" entries, so an unknown owner stays unknown.
    assert document["tenant_id"] == tenant_id


@pytest.mark.parametrize("gateway_type", [*HOSTILE, "Kong", "a" * 65])
def test_regression_cab3324_unusable_gateway_type_is_unknown(gateway_type) -> None:
    index, _ = _write(gateway_type=gateway_type, tenant_id="acme")
    assert index == "stoa-gw-unknown-acme-2026.12.30"


@pytest.mark.parametrize("gateway_type", [kind.value for kind in GatewayType])
@pytest.mark.parametrize("tenant_id", ["acme-2", "acme.eu", "acme_corp", "platform", "a" * 128])
def test_regression_cab3324_usable_names_are_kept(gateway_type, tenant_id) -> None:
    index, _ = _write(gateway_type=gateway_type, tenant_id=tenant_id)
    assert index == f"stoa-gw-{gateway_type}-{tenant_id}-2026.12.30"
    assert len(index) <= 255
