# Roll out explicit tool permissions

The control plane and ADR-070 gateway deny tools without an explicit allow.
Deleting a permission now revokes access. Set `STOA_MCP_SERVER_ID` to the catalog
server UUID when a gateway serves one MCP server. For a shared catalog, use
`STOA_MCP_TOOL_SERVER_IDS` to map exact canonical tool names to their catalog
server UUIDs. Replicas serving the same catalog require identical scope settings.
Each decision requires an explicit allow for the resolved server and exact tool
name. Missing scope denies access, with `server_id_not_configured` in the gateway
logs. Unscoped Control Plane checks still require at least one matching allow
and give any matching deny precedence.

## Inventory and approval (before deploying the check change)

An automatic tenant × tool cross join would grant unreviewed access. Historical
invocations alone also miss legitimate but infrequently used tools. There is no
complete offline entitlement source, so this rollout uses an operator-reviewed
manifest instead of an unconditional Alembic data migration.

1. Export existing permission rows and back up the database using the approved
   backup procedure. Keep the export and all manifests outside the repository.
2. Inventory every active tenant and its visible MCP servers and tools, including
   tenants with no permission rows. Reconcile tenant ownership, subscriptions,
   existing permissions, and recent successful calls with each tenant owner.
3. Record **every intended allow** as CSV columns `tenant_id,mcp_server_id,tool_name`
   with a header. Confirm server UUIDs and exact invocation names against the
   catalog. Keep explicit denies excluded; resolve any disputed grants before
   proceeding. Obtain owner sign-off for each tenant, including tenants that
   intentionally have no allows. This signed inventory is the completeness gate;
   SQL cannot infer a missing tenant or tool from an incomplete manifest.
4. Freeze permission and catalog changes through seeding and rollout. Confirm
   the server assignments and review same-name tools with different decisions
   across servers. During a mixed-version rollout, older gateways give a deny
   on any server precedence. Upgraded gateways follow the row for the serving
   server, so a tool allowed on A and denied on B can already run on A. Schedule
   the gateway upgrade after the SQL assertions below pass.

## Seed and assert

An authorized operator runs this against the intended PostgreSQL database using
an existing secure connection profile. This document does not execute it.
Save the following as a local SQL file beside `approved-tool-allows.csv`, then run
`psql -X --set=ON_ERROR_STOP=1 --file=seed-tool-allows.sql` from that directory.
First rehearse against a restored database. Do not put connection secrets in SQL.

```sql
\set ON_ERROR_STOP on
BEGIN;
CREATE TEMP TABLE approved_tool_allows (
    tenant_id varchar(255) NOT NULL CHECK (tenant_id <> ''),
    mcp_server_id uuid NOT NULL,
    tool_name varchar(255) NOT NULL CHECK (tool_name <> ''),
    PRIMARY KEY (tenant_id, mcp_server_id, tool_name)
) ON COMMIT DROP;
\copy approved_tool_allows FROM 'approved-tool-allows.csv' WITH (FORMAT csv, HEADER true)

LOCK TABLE tenant_tool_permissions IN EXCLUSIVE MODE;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM approved_tool_allows) THEN
        RAISE EXCEPTION 'Empty allow manifest: stop and review the inventory';
    END IF;
    IF EXISTS (
        SELECT 1 FROM approved_tool_allows a
        JOIN tenant_tool_permissions p USING (tenant_id, mcp_server_id, tool_name)
        WHERE p.allowed IS NOT TRUE
    ) THEN
        RAISE EXCEPTION 'Approved manifest conflicts with an explicit deny';
    END IF;
END $$;

INSERT INTO tenant_tool_permissions
    (id, tenant_id, mcp_server_id, tool_name, allowed, created_by, created_at, updated_at)
SELECT gen_random_uuid(), tenant_id, mcp_server_id, tool_name, true,
       'operator-reviewed-allow-seed', now(), now()
FROM approved_tool_allows
ON CONFLICT (tenant_id, mcp_server_id, tool_name) DO NOTHING;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM approved_tool_allows a
        LEFT JOIN tenant_tool_permissions p USING (tenant_id, mcp_server_id, tool_name)
        WHERE p.allowed IS DISTINCT FROM TRUE
    ) THEN
        RAISE EXCEPTION 'Missing explicit allow: rollout must not proceed';
    END IF;
END $$;
COMMIT;
```

The seed is idempotent and never changes an existing deny. Any assertion failure
aborts the transaction; stop the rollout and reconcile the manifest. Save the
insert count and assertion results with the owner-approved inventory. Validate
UUID generation availability during rehearsal; do not install extensions as part
of this procedure.

## Deploy and verify

Deploy the permission-check change only after the seed succeeds. Allow the
60-second permission cache to expire on every API replica (or restart replicas
through the normal deployment), and refresh signed policy artifacts through the
existing policy delivery procedure. Direct SQL does not invalidate API caches.
Verify one intended allow and one unlisted/explicitly denied tool per tenant via
the control plane and gateway, including both cold and warm cache checks. For
duplicate tool names, verify the allow and deny on their respective MCP servers.
Release the change freeze once every replica runs the scoped check and these
checks succeed.

If verification fails, halt rollout and restore the previous application through
the standard rollback procedure. Retain seed rows for investigation and review
the permission behavior of the target version before rolling back. Do not bulk-delete seed rows: rows may since have been reviewed
or changed, and deletion under the new check revokes access. Future tenants and
new tools must receive explicit reviewed allows before use.

## Denials before readiness drops

The gateway caches each tenant's policy for up to 60 seconds. Signed expiry
can shorten that interval. Jitter cuts up to 20% off the refresh delay
(48 to 60 seconds for the default TTL). An early wake-up can reuse a valid
entry, so replicas can still reach the same cache expiry together.

At cache expiry the gateway tries to fetch a fresh policy. If that fails,
it denies the affected tenant's calls immediately, even for a previous allow.
The failed refresh over an expired entry yields `permission_cache_expired`.
Once the gateway discards the entry, later attempts can report the fetch
error directly, such as `cp_unreachable`.

The policy check on `/ready` requires a fresh policy for every configured
boot tenant. With signer trust loaded, the readiness metric reports
`policy_not_loaded` until each boot tenant has loaded a policy at least
once. It then reports `policy_stale` if any boot tenant's last successful
load is more than one hour old or its artifact fails verification, including
signed expiry or signer removal. A successful load for another tenant
cannot clear either condition.

A failed refresh can still cause denials before readiness drops if that
tenant's last successful load remains within the one-hour limit and still
verifies. Other checks, including Control Plane health, can fail independently.

1. For early warning, check refresh failures by instance and cause with
   `sum by (instance, reason) (increase(stoa_tool_policy_refresh_failures_total{job="stoa-gateway"}[5m]))`.
   Match the instance and tenant in the gateway logs.
2. `StoaGatewayToolPolicyStale` fires after one minute with
   `stoa_tool_policy_readiness{reason="policy_stale"} == 1` on a configured
   gateway with successful scrapes. Check Control Plane connectivity and
   authentication, the artifact's validity period and the trusted signers.
3. Restore policy delivery and confirm that the affected tenant loads a
   fresh policy. Verify `stoa_tool_policy_readiness{reason="ok"} == 1` and
   repeat the tenant's allow and deny checks on the affected replica.
