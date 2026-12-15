# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""CAB-3043: Git catalog sync must enforce the creation rule without rejecting stored tenants."""

from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.catalog import CatalogSyncStatus, SyncStatus
from src.models.tenant import Tenant, TenantProvisioningStatus, TenantStatus
from src.services.catalog_sync_service import CatalogSyncService

VALID_ID = "Acme-" + "a" * 59
LONG_ID = VALID_ID + "b"


@pytest.fixture
def db() -> MagicMock:
    session = MagicMock(spec=AsyncSession)
    session.execute.return_value = MagicMock()
    session.execute.return_value.scalar_one_or_none.return_value = None
    return session


@pytest.fixture
def git() -> MagicMock:
    provider = MagicMock()
    provider.is_connected.return_value = True
    provider.get_head_commit_sha = AsyncMock(return_value="abc123")
    provider.get_full_tree_recursive = AsyncMock(return_value=[])
    provider.get_tenant = AsyncMock(
        return_value={
            "metadata": {"displayName": "Acme", "description": "Catalog tenant"},
            "spec": {"settings": {"region": "eu"}},
        }
    )
    return provider


@pytest.mark.parametrize("tenant_id", [VALID_ID, LONG_ID, "platform"], ids=["64", "65", "reserved"])
async def test_regression_catalog_sync_enforces_new_tenant_id_limit(
    db: MagicMock, git: MagicMock, tenant_id: str
) -> None:
    service = CatalogSyncService(db, git)

    if tenant_id != VALID_ID:
        with pytest.raises(ValueError, match=r"^Invalid new tenant ID$"):
            await service._ensure_tenant_from_git(tenant_id)
        db.execute.assert_awaited_once()
        git.get_tenant.assert_not_called()
        db.add.assert_not_called()
        return

    assert await service._ensure_tenant_from_git(tenant_id) is True
    git.get_tenant.assert_awaited_once_with(tenant_id)
    db.add.assert_called_once()
    tenant = db.add.call_args.args[0]
    assert isinstance(tenant, Tenant)
    assert tenant.id == tenant_id
    assert tenant.name == "Acme"
    assert tenant.description == "Catalog tenant"
    assert tenant.settings == {"region": "eu"}
    assert tenant.status == TenantStatus.ACTIVE.value
    assert tenant.provisioning_status == TenantProvisioningStatus.READY.value


@pytest.mark.parametrize("tenant_id,status", [(LONG_ID, TenantStatus.ACTIVE), ("archived", TenantStatus.ARCHIVED)])
async def test_regression_catalog_sync_preserves_existing_tenants(
    db: MagicMock, git: MagicMock, tenant_id: str, status: TenantStatus
) -> None:
    existing = Tenant(id=tenant_id, name="Stored tenant", status=status.value)
    before = existing.to_dict()
    db.execute.return_value.scalar_one_or_none.return_value = existing

    assert await CatalogSyncService(db, git)._ensure_tenant_from_git(tenant_id) is False
    db.execute.assert_awaited_once()
    assert list(db.execute.await_args.args[0].compile().params.values()) == [tenant_id]
    assert existing.to_dict() == before
    git.get_tenant.assert_not_called()
    db.add.assert_not_called()


@pytest.mark.parametrize(
    "second_id,existing", [(LONG_ID, False), ("beta", False), (LONG_ID, True)], ids=["mixed", "valid", "legacy"]
)
async def test_regression_catalog_sync_preflights_batch(
    db: MagicMock, git: MagicMock, second_id: str, existing: bool
) -> None:
    def lookup(statement: Select) -> MagicMock:
        result = MagicMock()
        (tenant_id,) = statement.compile().params.values()
        result.scalar_one_or_none.return_value = tenant_id if existing and tenant_id == second_id else None
        return result

    db.execute.side_effect = lookup
    git.parse_tree_to_tenant_apis.return_value = {VALID_ID: ["billing"], second_id: ["users"]}
    service = CatalogSyncService(db, git)
    with (
        patch.object(service, "_sync_tenant_apis_parallel", return_value=(1, 0)) as sync_apis,
        patch.object(service, "_soft_delete_missing_apis", return_value=0) as cleanup,
        patch.object(service, "sync_mcp_servers", return_value={"servers_synced": 0, "servers_failed": 0}) as sync_mcp,
    ):
        if second_id == LONG_ID and not existing:
            with pytest.raises(ValueError, match=r"^Invalid new tenant ID$"):
                await service.sync_all()
            db.add.assert_called_once()
            status = db.add.call_args.args[0]
            assert isinstance(status, CatalogSyncStatus)
            assert status.status == SyncStatus.FAILED.value
            assert status.errors == [{"error": "Invalid new tenant ID"}]
            assert db.commit.await_count == 2
            git.get_tenant.assert_not_called()
            sync_apis.assert_not_called()
            cleanup.assert_not_called()
            sync_mcp.assert_not_called()
            return

        status = await service.sync_all()
        assert status.status == SyncStatus.SUCCESS.value
        assert status.items_synced == 2
        added = [args[0] for args, _ in db.add.call_args_list if isinstance(args[0], Tenant)]
        expected = [VALID_ID] if existing else [VALID_ID, second_id]
        assert [tenant.id for tenant in added] == expected
        assert git.get_tenant.await_args_list == [call(tid) for tid in expected]
        assert [args[0] for args, _ in sync_apis.await_args_list] == [VALID_ID, second_id]
        cleanup.assert_awaited_once()
        sync_mcp.assert_awaited_once()
