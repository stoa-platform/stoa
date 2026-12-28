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

1. Freeze tenant, subscription, catalog and permission changes through rollout.
   Export all permission rows and take a database backup. Verify a restore in
   isolation before writing. Keep backups, exports and approvals in restricted
   storage outside the repository. For an urgent revocation, halt the rollout,
   record an explicit deny immediately and verify it takes effect. Deleting a
   row can leave access open under the old checks. Restart from a fresh backup
   and inventory.
2. Start from `SELECT id, uuid, status FROM tenants ORDER BY id` without a status
   filter. Use an authorized role with full visibility for all exports and
   checks. Set `row_security = off` in the export session so a row security
   filter raises an error. Include suspended and archived tenants, tenants
   without tools and tenants with **zero permission rows**. Reconcile each tenant's visible
   servers and tools with subscriptions, existing rows and recent successful calls.
   Have the tenant owner approve each expected allow, explicit deny and intentional
   absence. Stop on disputed rights, stale rows or missing approval. Handle any
   required revocations or new explicit denies separately and restart inventory.
3. Produce two owner-approved CSV files with headers in the order shown. Keep
   the approval reference and checksum of each file with the export. Verify both
   files against the signed decisions before every run. Counts alone cannot
   detect a substituted tool.
   - `approved-tenants.csv` — `tenant_id,tenant_uuid,expected_allows`. Record
     each tenant's ID and stable UUID once, with its approved allow count,
     including a signed zero when no tools should be allowed.
   - `approved-tool-allows.csv` — `tenant_id,mcp_server_id,tool_name`. List
     every approved allow, including existing ones. Use the exact server UUID
     and invocation name. An alias needs its own allow and a canonical allow
     on that server. Exclude denies and intentional absences.
4. Confirm the server assignments and review same-name tools with different decisions
   across servers. During a mixed-version rollout, older gateways give a deny
   on any server precedence. Upgraded gateways follow the row for the serving
   server, so a tool allowed on A and denied on B can already run on A. Schedule
   the gateway upgrade after the SQL assertions below pass.

### Synthetic example

On fictional server `00000000-0000-4000-8000-000000000001`, the owner of
`sample-a` approves one allow. Only `reports.read` goes in the allow CSV.
The owner of `sample-b`, which has no rows, approves zero. Both tenants
must appear in the tenant CSV with counts of 1 and 0 respectively.

| Tenant | Tool | Before | Seed action | After activation |
| --- | --- | --- | --- | --- |
| sample-a | reports.read | Absent | Insert true once | Allow |
| sample-a | reports.delete | Explicit false | Preserve false | Deny |
| sample-a | reports.share | Absent | Leave absent | Deny |
| sample-b | reports.read | Absent | Leave absent | Deny |

## Seed and assert

An authorized operator runs this against the intended PostgreSQL database using
an existing secure connection profile. This document does not execute it.
Save the following as `seed-tool-allows.sql` beside both CSV files, then run
`psql -X --set=ON_ERROR_STOP=1 --file=seed-tool-allows.sql` from that directory.
First rehearse against a restored database. Do not put connection secrets in SQL.
Capture the output in restricted storage. Treat returned IDs as provisional
until the transaction commits.

```sql
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL READ COMMITTED;
SET LOCAL row_security = off;
SET LOCAL lock_timeout = '5s';
CREATE TEMP TABLE approved_tenants (
    tenant_id varchar(255) PRIMARY KEY,
    tenant_uuid uuid UNIQUE NOT NULL,
    expected_allows integer NOT NULL CHECK (expected_allows >= 0)
) ON COMMIT DROP;
\copy approved_tenants FROM 'approved-tenants.csv' WITH (FORMAT csv, HEADER true)

CREATE TEMP TABLE approved_tool_allows (
    tenant_id varchar(255) NOT NULL REFERENCES approved_tenants (tenant_id),
    mcp_server_id uuid NOT NULL,
    tool_name varchar(255) NOT NULL CHECK (tool_name <> ''),
    PRIMARY KEY (tenant_id, mcp_server_id, tool_name)
) ON COMMIT DROP;
\copy approved_tool_allows FROM 'approved-tool-allows.csv' WITH (FORMAT csv, HEADER true)

LOCK TABLE tenants IN SHARE MODE;
LOCK TABLE tenant_tool_permissions IN EXCLUSIVE MODE;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM approved_tenants) OR EXISTS (
        SELECT 1 FROM tenants t FULL JOIN approved_tenants r
          ON t.id = r.tenant_id AND t.uuid = r.tenant_uuid
        WHERE t.id IS NULL OR r.tenant_id IS NULL
    ) THEN
        RAISE EXCEPTION 'Approved roster does not cover the current tenants';
    END IF;
    IF EXISTS (
        SELECT 1 FROM approved_tenants r
        LEFT JOIN approved_tool_allows a USING (tenant_id)
        GROUP BY r.tenant_id, r.expected_allows
        HAVING count(a.tool_name) <> r.expected_allows
    ) THEN
        RAISE EXCEPTION 'Allow count differs from tenant approval';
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
ON CONFLICT (tenant_id, mcp_server_id, tool_name) DO NOTHING
RETURNING id, tenant_id, mcp_server_id, tool_name;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM approved_tool_allows a
        LEFT JOIN tenant_tool_permissions p USING (tenant_id, mcp_server_id, tool_name)
        WHERE p.allowed IS DISTINCT FROM TRUE
    ) THEN
        RAISE EXCEPTION 'Missing explicit allow: rollout must not proceed';
    END IF;
    IF EXISTS (
        SELECT 1 FROM tenant_tool_permissions p
        LEFT JOIN approved_tool_allows a USING (tenant_id, mcp_server_id, tool_name)
        WHERE p.allowed AND a.tenant_id IS NULL
    ) THEN
        RAISE EXCEPTION 'Existing allow outside approved manifest';
    END IF;
END $$;
COMMIT;
```

## Stop or proceed before activation

Rehearse twice on the restored copy. The second run must insert zero rows.
A header-only allow file is valid only when every owner approved zero and
there are no existing allows. Verify UUID generation during rehearsal.

1. On any error, stop. The failing transaction rolls back when `psql` exits.
   Keep the previous checks in place. Resolve the discrepancy with the owner
   and repeat the rehearsal before retrying.
2. After commit, compare a fresh export with the backup and signed decisions.
   The only changes permitted are new approved allows. Check every original
   deny, every intentional absence and both directions of the allow comparison
   per tenant and server. Record inserted IDs, counts and assertion results.
   Recheck the roster and catalog for drift before activation.
3. If any comparison fails, keep the freeze and halt activation. Have the
   database operator rehearse and apply a scoped restore from the verified
   backup and insertion record. Restore only affected permission rows to their
   prior state. Stop for reconciliation if any row changed since the seed.
   Verify against the original export and refresh caches and signed policies
   before resuming service. Never revert unrelated database writes.

## Deploy and verify

Deploy the permission-check change only after all checks above pass. Allow the
60-second permission cache to expire on every API replica (or restart replicas
through the normal deployment), and refresh signed policy artifacts through the
existing policy delivery procedure. Direct SQL does not invalidate API caches.
For each active tenant, verify an intended allow where present, an explicit deny
where present and an unlisted tool via the control plane and gateway, with cold
and warm caches. For zero-allow tenants, expect only denials. Verify inactive
tenants against the signed inventory without reactivating them. For
duplicate tool names, verify the allow and deny on their respective MCP servers.
Release the change freeze once every replica runs the scoped check and these
checks succeed.

If verification fails, halt rollout. Keep the freeze until rollback and
reconciliation are complete. Before restoring the previous application,
check whether it would reopen access to unlisted tools. Resolve any exposure
before proceeding with the standard rollback. Retain seed rows for investigation.
Do not bulk-delete them. Rows may have changed, and deletion under the new
check revokes access. Future tenants and new tools must receive explicit
reviewed allows before use.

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
