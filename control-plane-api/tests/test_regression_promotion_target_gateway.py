# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""A promotion that names no target gateway must select it predictably, or list the candidates."""

from dataclasses import replace

import pytest

from src.models.promotion import PromotionStatus
from src.services.api_lifecycle.errors import ApiLifecycleGatewayAmbiguousError
from tests.test_api_lifecycle_promotion import (
    _actor,
    _api,
    _deploy_sync_publish_source,
    _gateway,
    _promote_command,
    _service,
)


async def test_regression_promotion_uses_the_only_healthy_gateway() -> None:
    healthy = _gateway(environment="staging", name="staging-b")
    service, repository, _, _ = _service(
        api=_api(),
        gateways=[_gateway(), _gateway(environment="staging", name="staging-a", status="offline"), healthy],
    )
    await _deploy_sync_publish_source(service, repository)

    outcome = await service.promote_to_environment(_promote_command(), _actor())

    assert outcome.target_gateway_instance_id == healthy.id


@pytest.mark.parametrize("statuses", [("online", "online"), ("offline", "degraded"), ("maintenance",)])
async def test_regression_promotion_refusal_lists_the_candidate_ids(statuses: tuple[str, ...]) -> None:
    targets = [
        _gateway(environment="staging", name=f"staging-{index}", status=status) for index, status in enumerate(statuses)
    ]
    service, repository, audit, _ = _service(api=_api(), gateways=[_gateway(), *targets])
    await _deploy_sync_publish_source(service, repository)

    with pytest.raises(ApiLifecycleGatewayAmbiguousError) as refusal:
        await service.promote_to_environment(_promote_command(), _actor())

    assert all(f"id={gateway.id}, status={gateway.status}" in str(refusal.value) for gateway in targets)
    assert audit.events[-1]["status_code"] == 409
    assert repository.promotions == {}


@pytest.mark.parametrize("status", [PromotionStatus.PROMOTING, PromotionStatus.PROMOTED])
async def test_regression_repeated_promotion_stays_on_its_gateway(status: PromotionStatus) -> None:
    first = _gateway(environment="staging", name="staging-a")
    second = _gateway(environment="staging", name="staging-b", status="offline")
    service, repository, _, _ = _service(api=_api(), gateways=[_gateway(), first, second])
    await _deploy_sync_publish_source(service, repository)
    await service.promote_to_environment(_promote_command(), _actor())
    next(iter(repository.promotions.values())).status = status.value

    repository.gateways[first.id] = replace(first, status="offline")
    repository.gateways[second.id] = replace(second, status="online")
    again = await service.promote_to_environment(_promote_command(), _actor())

    assert again.target_gateway_instance_id == first.id
    assert {gateway_id for _, gateway_id in repository.deployments}.isdisjoint({second.id})
