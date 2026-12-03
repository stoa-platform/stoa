# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression coverage for malformed OpenAPI path items and operations."""

import pytest

from src.services.api_lifecycle.errors import ApiLifecycleSpecValidationError
from src.services.api_lifecycle.ports import ValidateApiDraftCommand
from tests.test_api_lifecycle_service import OPENAPI_SPEC, _actor, _command, _service


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path_item", "expected_code"),
    [
        pytest.param("invalid", "openapi_path_item_invalid", id="string-path-item"),
        pytest.param(["invalid"], "openapi_path_item_invalid", id="list-path-item"),
        pytest.param({"get": "invalid"}, "openapi_operation_invalid", id="string-get-operation"),
    ],
)
async def test_regression_cab_2891_validate_draft_rejects_malformed_path_entries(
    path_item: str | list[str] | dict[str, str], expected_code: str
) -> None:
    service, repository, _ = _service()
    actor = _actor()
    spec = {**OPENAPI_SPEC, "paths": {"/payments": path_item}}
    draft = await service.create_draft(_command(openapi_spec=spec), actor)

    with pytest.raises(ApiLifecycleSpecValidationError) as exc:
        await service.validate_draft(ValidateApiDraftCommand(tenant_id=draft.tenant_id, api_id=draft.api_id), actor)

    assert exc.value.code == expected_code
    assert repository.rows[(draft.tenant_id, draft.api_id)].status == "draft"
