"""A telemetry entry cannot choose an arbitrary index name."""

import json

import pytest

from src.models.gateway_instance import GatewayType
from src.opensearch.log_writer import LogWriter
from src.services.telemetry_collector import TelemetryCollector
from src.tenant_id import is_valid_tenant_id

HOSTILE = ["", "acme,other", "*", "../x", "a b", "acme\n", 'acme"', "acme:1", "a" * 129, None]
NOT_NAMES = [False, True, 1.5, float("nan"), {"id": "acme"}, ["acme"]]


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


@pytest.mark.parametrize("tenant_id", NOT_NAMES)
def test_regression_cab3324_a_value_that_is_not_a_name_belongs_to_no_tenant(tenant_id) -> None:
    index, document = _write(gateway_type="kong", tenant_id=tenant_id)
    assert index == "stoa-gw-kong-__unattributed__-2026.12.30"
    # Its text form, such as "False", can be the name of a real tenant.
    assert isinstance(document["tenant_id"], str)
    assert not is_valid_tenant_id(document["tenant_id"])
    assert document["tenant_id"] != "platform"


@pytest.mark.parametrize("gateway_type", [*HOSTILE, *NOT_NAMES[:2], *NOT_NAMES[4:], "Kong", "a" * 65])
def test_regression_cab3324_unusable_gateway_type_is_unknown(gateway_type) -> None:
    index, document = _write(gateway_type=gateway_type, tenant_id="acme")
    assert index == "stoa-gw-unknown-acme-2026.12.30"
    assert isinstance(document["gateway_type"], str)


@pytest.mark.parametrize("gateway_type", [kind.value for kind in GatewayType])
@pytest.mark.parametrize("tenant_id", ["acme-2", "acme.eu", "acme_corp", "platform", "a" * 128])
def test_regression_cab3324_usable_names_are_kept(gateway_type, tenant_id) -> None:
    index, _ = _write(gateway_type=gateway_type, tenant_id=tenant_id)
    assert index == f"stoa-gw-{gateway_type}-{tenant_id}-2026.12.30"
    assert len(index) <= 255


def test_regression_cab3324_numeric_values_are_stored_as_text() -> None:
    index, document = _write(gateway_type=7, tenant_id=7)
    assert index == "stoa-gw-7-7-2026.12.30"
    assert (document["gateway_type"], document["tenant_id"]) == ("7", "7")
