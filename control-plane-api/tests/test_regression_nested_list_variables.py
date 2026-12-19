# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.variable_resolver import VariableResolver


def test_regression_nested_list_variables():
    template = {"matrix": [["${ENV}"], [{"name": "app-${ENV}"}, 42, None]]}

    result = VariableResolver().resolve_dict(template, {"ENV": "dev"})

    assert result == {"matrix": [["dev"], [{"name": "app-dev"}, 42, None]]}
    assert template["matrix"][0] == ["${ENV}"]
