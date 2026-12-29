# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Freeze the subscription snapshot bytes that the gateway hashes too (CAB-3221)."""

import hashlib
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest
from pydantic import ValidationError

from src.schemas.subscription import SubscriptionSnapshot, SubscriptionSnapshotEntry

ENTRY = {
    "tenant_id": "acme",
    "api_id": "00000000-0000-0000-0000-0000000000a1",
    "oauth_client_id": 'client-é "東京"\n',
    "subscription_id": UUID(int=1),
    "security_profile": "fapi_advanced",
    "rate_limit": 5,
    "expires_at": datetime(2027, 1, 2, 5, 4, 5, 600, tzinfo=timezone(timedelta(hours=2))),
    "key_expires_at": None,
    "using_previous_key": False,
}
CANONICAL = (
    '{"gateway_id":"00000000-0000-0000-0000-0000000000f1","generated_at":"2026-12-28T10:00:00.000000Z",'
    '"generation":7,"subscriptions":[{"api_id":"00000000-0000-0000-0000-0000000000a1",'
    '"expires_at":"2027-01-02T03:04:05.000600Z","key_expires_at":null,'
    '"oauth_client_id":"client-é \\"東京\\"\\n","rate_limit":5,"security_profile":"fapi_advanced",'
    '"subscription_id":"00000000-0000-0000-0000-000000000001","tenant_id":"acme","using_previous_key":false}]}'
)


def _snapshot(**fields) -> SubscriptionSnapshot:
    values = {"gateway_id": UUID(int=0xF1), "generation": 7, "generated_at": datetime(2026, 12, 28, 10, tzinfo=UTC)}
    return SubscriptionSnapshot(**values | {"subscriptions": [ENTRY]} | fields)


def test_regression_cab3221_canonical_bytes_and_hash_are_frozen() -> None:
    snapshot = _snapshot()
    assert snapshot.canonical() == CANONICAL.encode()
    assert snapshot.sha256 == "6b4d5e0b008845995475bb7233627bd0f205ae616bfc60b57b4b26c61b330027"
    assert snapshot.sha256 == hashlib.sha256(CANONICAL.encode()).hexdigest()
    assert snapshot.model_dump(mode="json")["sha256"] == snapshot.sha256
    assert _snapshot(subscriptions=[]).sha256 != _snapshot(subscriptions=[], generation=8).sha256


@pytest.mark.parametrize("field", list(ENTRY))
def test_regression_cab3221_every_entry_field_is_required(field: str) -> None:
    with pytest.raises(ValidationError, match=field):
        SubscriptionSnapshotEntry(**{name: value for name, value in ENTRY.items() if name != field})


@pytest.mark.parametrize(
    "change", [{"security_profile": "api_key"}, {"rate_limit": 0}, {"tenant_id": ""}, {"extra": 1}]
)
def test_regression_cab3221_invalid_entry_is_refused(change: dict) -> None:
    with pytest.raises(ValidationError):
        SubscriptionSnapshotEntry(**ENTRY | change)
