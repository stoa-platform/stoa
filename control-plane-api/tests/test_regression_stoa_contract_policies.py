# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for the STOA contract mapper's policies passthrough."""

from copy import deepcopy

import pytest

from src.adapters.stoa.mappers import map_uac_to_stoa_contract


def test_contract_mapping_preserves_policy_array_and_required_policies():
    policies = [
        {
            "type": "consumer_quota",
            "config": {"consumers": [{"consumer_id": "reader", "rate_limit_per_minute": 5}]},
        },
        {"type": "custom_policy", "config": {"enabled": True}},
    ]
    expected_policies = deepcopy(policies)

    payload = map_uac_to_stoa_contract({"policies": policies, "required_policies": ["auth-jwt"]})

    assert payload["policies"] == expected_policies
    assert payload["required_policies"] == ["auth-jwt"]


@pytest.mark.parametrize("contract_spec", [{}, {"policies": None}], ids=["absent", "none"])
def test_contract_mapping_omits_unset_policies(contract_spec):
    payload = map_uac_to_stoa_contract(contract_spec)

    assert "policies" not in payload


def test_contract_mapping_preserves_empty_policy_array():
    payload = map_uac_to_stoa_contract({"policies": []})

    assert payload["policies"] == []


@pytest.mark.parametrize("policies", [{}, {"type": "consumer_quota", "config": {}}])
def test_contract_mapping_rejects_policy_object(policies):
    with pytest.raises(ValueError, match="policies must be a list"):
        map_uac_to_stoa_contract({"policies": policies})


@pytest.mark.parametrize(
    "policy",
    [None, {}, {"type": "consumer_quota"}, {"type": 1, "config": {}}, {"type": "consumer_quota", "config": []}],
)
def test_contract_mapping_rejects_malformed_policy_entries(policy):
    with pytest.raises(ValueError, match="each policy must contain"):
        map_uac_to_stoa_contract({"policies": [policy]})
