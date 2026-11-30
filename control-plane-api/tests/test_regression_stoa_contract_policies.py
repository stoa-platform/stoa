# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for the STOA contract mapper's policies passthrough."""

from copy import deepcopy

import pytest

from src.adapters.stoa.mappers import map_uac_to_stoa_contract


def test_contract_mapping_preserves_policy_object_and_required_policies():
    policies = {
        "consumer_quota": {"consumers": [{"consumer_id": "reader", "rate_limit_per_minute": 5}]},
        "custom_policy": {"enabled": True},
    }
    expected_policies = deepcopy(policies)

    payload = map_uac_to_stoa_contract({"policies": policies, "required_policies": ["auth-jwt"]})

    assert payload["policies"] == expected_policies
    assert payload["required_policies"] == ["auth-jwt"]


@pytest.mark.parametrize("contract_spec", [{}, {"policies": None}], ids=["absent", "none"])
def test_contract_mapping_omits_unset_policies(contract_spec):
    payload = map_uac_to_stoa_contract(contract_spec)

    assert "policies" not in payload


def test_contract_mapping_preserves_empty_policy_object():
    payload = map_uac_to_stoa_contract({"policies": {}})

    assert payload["policies"] == {}


def test_contract_mapping_preserves_policy_array():
    policies = [
        {
            "type": "consumer_quota",
            "config": {"consumers": [{"consumer_id": "reader", "rate_limit_per_minute": 5}]},
        }
    ]
    expected_policies = deepcopy(policies)

    payload = map_uac_to_stoa_contract({"policies": policies})

    assert payload["policies"] == expected_policies
