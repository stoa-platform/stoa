"""Regression coverage for OpenAPI path validation during draft validation."""

import pytest

from src.services.api_lifecycle.errors import ApiLifecycleSpecValidationError
from src.services.api_lifecycle.ports import ValidateApiDraftCommand
from tests.test_api_lifecycle_service import OPENAPI_SPEC, _actor, _command, _service


@pytest.mark.asyncio
async def test_regression_cab_2858_validate_draft_rejects_path_without_leading_slash() -> None:
    service, repository, _ = _service()
    spec = {
        **OPENAPI_SPEC,
        "paths": {"widgets": {"get": {"responses": {"200": {"description": "ok"}}}}},
    }
    await service.create_draft(_command(openapi_spec=spec), _actor())

    with pytest.raises(ApiLifecycleSpecValidationError) as exc:
        await service.validate_draft(ValidateApiDraftCommand(tenant_id="acme", api_id="payments-api"), _actor())

    assert exc.value.code == "openapi_path_invalid"
    assert repository.rows[("acme", "payments-api")].status == "draft"
