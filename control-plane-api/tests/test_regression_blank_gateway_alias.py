# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.catalog_api_definition import extract_target_gateway_names


def test_regression_blank_gateway_alias() -> None:
    gateways = [{"instance": "   "}, {"gateway": ""}, {"name": "\t"}, {"instance": "gw-ok"}]

    assert extract_target_gateway_names({"gateways": gateways}) == ["gw-ok"]
