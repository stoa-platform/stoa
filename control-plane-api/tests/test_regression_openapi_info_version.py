# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression coverage for OpenAPI info and version checks during draft validation."""

import pytest

from src.services.api_lifecycle.errors import ApiLifecycleSpecValidationError
from src.services.api_lifecycle.ports import ValidateApiDraftCommand
from tests.test_api_lifecycle_service import OPENAPI_SPEC, SWAGGER_SPEC, _actor, _command, _service


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("removed_field", "overrides", "expected_code"),
    [
        pytest.param("info", {}, "openapi_info_missing", id="missing-info"),
        pytest.param("info", {"info": "Payments API"}, "openapi_info_missing", id="non-object-info"),
        pytest.param("openapi", {}, "openapi_version_missing", id="missing-version"),
        pytest.param("openapi", {"swagger": "1.2"}, "swagger_version_unsupported", id="unsupported-swagger-version"),
        pytest.param("openapi", {"swagger": "2.1"}, "swagger_version_unsupported", id="swagger-2.1"),
        pytest.param("openapi", {"swagger": "20.0"}, "swagger_version_unsupported", id="swagger-20.0"),
        pytest.param("openapi", {"swagger": "2foo"}, "swagger_version_unsupported", id="swagger-2foo"),
    ],
)
async def test_regression_cab_2892_validate_draft_rejects_invalid_info_or_version(
    removed_field: str, overrides: dict[str, str], expected_code: str
) -> None:
    spec = OPENAPI_SPEC.copy()
    del spec[removed_field]
    spec.update(overrides)

    service, repository, _ = _service()
    actor = _actor()
    draft = await service.create_draft(_command(openapi_spec=spec), actor)
    command = ValidateApiDraftCommand(tenant_id=draft.tenant_id, api_id=draft.api_id)

    with pytest.raises(ApiLifecycleSpecValidationError) as exc:
        await service.validate_draft(command, actor)

    assert exc.value.code == expected_code
    assert repository.rows[(draft.tenant_id, draft.api_id)].status == "draft"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "version",
    [
        "30.0.0",
        "3foo",
        "3.0.invalid",
        pytest.param("3.\u0660.\u0661", id="arabic-indic-digits"),
        pytest.param("3.\uff10.\uff10", id="fullwidth-digits"),
    ],
)
async def test_regression_validate_draft_rejects_malformed_openapi_versions(version: str) -> None:
    spec = {**OPENAPI_SPEC, "openapi": version}
    service, repository, _ = _service()
    actor = _actor()
    draft = await service.create_draft(_command(openapi_spec=spec), actor)
    command = ValidateApiDraftCommand(tenant_id=draft.tenant_id, api_id=draft.api_id)

    with pytest.raises(ApiLifecycleSpecValidationError) as exc:
        await service.validate_draft(command, actor)

    assert exc.value.code == "openapi_version_unsupported"
    assert repository.rows[(draft.tenant_id, draft.api_id)].status == "draft"


@pytest.mark.asyncio
@pytest.mark.parametrize("version", ["3.0.3", "3.1.0"])
async def test_regression_validate_draft_accepts_valid_openapi_versions(version: str) -> None:
    spec = {**OPENAPI_SPEC, "openapi": version}
    service, repository, _ = _service()
    actor = _actor()
    draft = await service.create_draft(_command(openapi_spec=spec), actor)
    command = ValidateApiDraftCommand(tenant_id=draft.tenant_id, api_id=draft.api_id)

    outcome = await service.validate_draft(command, actor)

    assert outcome.validation.spec_version == version
    assert repository.rows[(draft.tenant_id, draft.api_id)].status == "ready"


@pytest.mark.asyncio
async def test_regression_validate_draft_accepts_swagger_2_0() -> None:
    service, repository, _ = _service()
    actor = _actor()
    draft = await service.create_draft(_command(openapi_spec=SWAGGER_SPEC), actor)
    command = ValidateApiDraftCommand(tenant_id=draft.tenant_id, api_id=draft.api_id)

    outcome = await service.validate_draft(command, actor)

    assert outcome.validation.spec_version == "2.0"
    assert repository.rows[(draft.tenant_id, draft.api_id)].status == "ready"
