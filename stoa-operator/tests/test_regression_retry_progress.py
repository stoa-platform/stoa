# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""The delay before a retry must survive the schema of the CRDs."""

import kopf
import pytest
from kopf._cogs.configs.progress import ProgressRecord
from src import main

from tests.test_regression_status_schema import prune, status_schema

RECORD = ProgressRecord(
    started="2026-01-01T00:00:00+00:00",
    delayed="2026-01-01T00:01:00+00:00",
    retries=1,
    success=False,
    failure=False,
)


@pytest.mark.parametrize("plural", ["gatewayinstances", "gatewaybindings"])
async def test_regression_retry_delay_is_kept_by_the_cluster(plural, mocker):
    mocker.patch.object(main, "start_http_server")
    mocker.patch.object(main.cp_client, "connect")
    settings = kopf.OperatorSettings()
    await main.on_startup(settings=settings)
    storage = settings.persistence.progress_storage

    patch = kopf.Patch()
    storage.store(key="on_create", record=RECORD, body=kopf.Body({}), patch=patch)
    stored = {**patch, "status": prune(dict(patch.get("status", {})), status_schema(plural))}

    found = storage.fetch(key="on_create", body=kopf.Body(stored))
    assert found is not None
    assert (found["delayed"], found["retries"]) == (RECORD["delayed"], 1)
