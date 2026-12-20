---
title: "ADR-077 — PostgreSQL row-level security for tenant isolation"
status: proposed
date: 2026-11-30
---

# ADR-077 — PostgreSQL row-level security for tenant isolation

## Status

Proposed.

## Context

The delivered model uses one Keycloak application realm, tenant groups, and a verified `tenant_id` access-token claim. ADR-074 (stoa-docs) records that model and supersedes ADR-026 (stoa-docs). Fail-closed tenant checks are already in place at the gateway and control-plane API. The control plane uses a shared PostgreSQL database. This database-layer step proposes a boundary that still holds when a tenant query omits its application filter. Existing authentication, RBAC, per-user checks, and API tenant checks continue to apply. [Tenant and federation foundations](tenant-federation-foundations.md) · [API tenant authorization](../../control-plane-api/src/auth/rbac.py)

The multi-tenant feature line in `SYSTEM_PROMPT_PREFIX` in `chat_security.py` describes separate realms and schemas. Replace it in a follow-up with the wording below. It describes the delivered model without claiming that RLS is active. [Chat system prompt](../../control-plane-api/src/services/chat_security.py)

> - Multi-Tenant Architecture: one Keycloak application realm with a group per tenant, a shared PostgreSQL database, and tenant access enforced by the gateway and control-plane API from the verified tenant_id claim

## Decision

### Tables and ownership

Use the existing string tenant identifier. The tenant registry uses `tenants.id` in its policy, and `tenants.uuid` identifies a particular tenant lifetime. A signed slug alone cannot distinguish two lifetimes. Keep slug reuse blocked unless the lifecycle operation can verify both that prior rows are outside tenant-visible storage and that prior credentials and queued work can no longer authorize access. Preserve failed-bootstrap retries only when those checks pass. If reuse is required while prior rows are retained in the same tables, first migrate those tables to the immutable ownership key and validate credentials and jobs against that key before binding context. [Tenant model](../../control-plane-api/src/models/tenant.py) · [Tenant lifecycle](../../control-plane-api/src/routers/tenants.py)

The inventory starts with the control-plane API models and includes known differences from the migration history. Verify ownership, relation type and grants against the migrated PostgreSQL schema before activating each batch. [Models](../../control-plane-api/src/models/) · [Migrations](../../control-plane-api/alembic/versions/)

| Scope | Relations and disposition |
| --- | --- |
| Direct tenant ownership — API and access | `api_catalog`, `mcp_tools_catalog`, `backend_apis`, `contracts`, `mcp_generated_tools`, `consumers`, `credential_mappings`, `mcp_server_subscriptions`, `oauth_clients`, `plans`, `saas_api_keys`, `subscriptions`, `tenant_cas`, `signed_certificates`, `tenant_tool_permissions`, `tool_policy_versions` |
| Direct tenant ownership — operations | `deployments`, `deployment_logs`, `onboarding_progress`, `promotions`, `skills`, `tenant_webhooks`, `workflow_templates`, `workflow_instances`, `master_accounts`, `sub_accounts` |
| Direct tenant ownership — usage and security | `audit_events`, `chat_conversations`, `chat_token_usage`, `department_budgets`, `llm_budgets`, `llm_providers`, `llm_spend_events`, `quota_usage`, `security_events`, `security_findings`, `security_scans`, `security_baselines`, `usage_summaries` |
| Nullable `tenant_id` | `external_mcp_servers`, `gateway_instances`, `gateway_policies`, `gateway_policy_bindings`, `mcp_servers`, `oauth_pending_sessions`, `pipeline_traces`, `portal_applications`, and the migration-defined `mcp_error_snapshots`. Non-null tenant rows follow the same policy. Classify null rows by their actual use before enabling RLS. [Error snapshot migration](../../control-plane-api/alembic/versions/006_create_mcp_error_snapshots.py) |
| Tenant registry | `tenants` uses `id` for tenant visibility. Provisioning and deletion use explicitly authorized lifecycle operations. |
| Audit relations from migration 107 | Apply the tenant predicate to `audit_chain_heads` and protect `audit_events_redacted` as a view over `audit_events` where these relations exist. Coordinate with the audit migration's own rollout and approvals. |
| Ownership through a parent | `api_gateway_assignments` and `gateway_deployments` through `api_catalog`, `chat_messages` through `chat_conversations`, `protocol_bindings` through `contracts`, `sub_account_tools` through `sub_accounts`, `webhook_deliveries` through `tenant_webhooks`, `workflow_step_results` and `workflow_audit_logs` through `workflow_instances`, `external_mcp_server_tools` and `mcp_server_tools` through their server, and `mcp_tool_access` through `mcp_server_subscriptions`. Protect child and parent together. |
| Separate access privileges | Keep `access_requests`, `audit_emit_idempotency`, `catalog_sync_status`, `mcp_connector_templates`, `prospect_feedback`, `proxy_backends`, and `pseudonymized_audit_erasures` on their explicit platform or service access paths. Grant only the operations each path needs. |
| Externally owned relations | `invites` has a `tenant_id` and `prospect_events` references invites. The landing service owns both tables. Limit control-plane access to authorized read-only prospect reporting and coordinate any policy changes with the owner. [Invite mapping](../../control-plane-api/src/models/invite.py) |
| Retired table | `execution_logs` still has an ORM mapping. Alembic revision 092 drops the table, so omit it from policy DDL on migrated schemas. If a supported deployment still has the table, resolve its access as part of the schema inventory before rollout. [Execution log removal](../../control-plane-api/alembic/versions/092_drop_execution_logs.py) |

Apply `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` on protected tables. For tenant roles, compare the row's tenant key with `NULLIF(current_setting('app.tenant_id', true), '')`. Use `USING` for visible or target rows and `WITH CHECK` for inserted and updated rows. A missing or empty setting hides all rows from reads, updates, and deletes, and causes inserts to fail. With a valid setting, attempts to insert rows for another tenant or reassign rows to another tenant fail. Make the tenant match a restrictive policy and pair it with permissive policies and grants for the permitted commands. Keep platform policy roles separate from tenant policy roles. Preserve append-only restrictions and withhold whole-table privileges outside RLS, including `TRUNCATE` and `REFERENCES`.

For a child with one authoritative parent, check the parent's ownership under RLS in both policy clauses. Where several references can affect ownership or a parent check would make a hot path too expensive, add a tenant key and enforce its consistency with tenant-qualified constraints. Check secondary references, including gateway assignments, webhook subscriptions, and federation links, before cutover. PostgreSQL integrity checks can cross the RLS boundary. Review tenant-facing constraint errors, cascades, global unique keys, and `ON CONFLICT` behavior for disclosure or modification of another tenant's data. Review direct grants on partitions, views, and database functions alongside their base tables.

An absent tenant key conveys no tenant access. Explicitly published catalog entries and supported platform-wide resources may be exposed through separate read-only projections with approved rows and columns. Retain audience and operation checks on those paths. A nullable binding that belongs to a tenant through its API or gateway must be assigned verified ownership before tenants can access it. Null rows used for bootstrap, unowned telemetry, or legacy data stay on purpose-specific paths or are repaired before enforcement. Apply the same review to reserved pseudo-tenant values used for platform or unattributed records.

For `audit_events_redacted`, use a security-barrier view owned by a dedicated non-login, non-bypass role subject to the same tenant predicate on `audit_events`. Apply the predicate in the view as well so it remains tenant-scoped during a base-table policy rollback. Move the current redaction lookup into the view and give its owner read access to only the erasure columns needed for that lookup. The current helper runs with its caller's privileges. Moving the lookup into the view lets the redacted reader retain `SELECT` on the view alone, with no direct lookup or base-table grants. If redacted reporting across tenants is required, give it a separate view, owner and read policy. [Audit view migration](../../control-plane-api/alembic/versions/107_audit_immutability_pseudonymization.py)

### Transaction context and database roles

After authentication and authorization, the API resolves one effective tenant for each tenant transaction. For an ordinary caller this is the validated claim. For `cpi-admin` operating on one tenant it is the authorized, validated target. Route fields and headers cannot establish tenant identity. An absent or invalid context stops a tenant operation before tenant SQL runs. Workers resolve tenant ownership from an authenticated event, a verified assignment, or an authorized service lookup before opening each tenant transaction. For an OAuth callback without caller tenant context, use a dedicated operation that validates and consumes the pending state and returns the verified tenant and the minimum data needed to complete the callback. Continue tenant-owned database work in a scoped transaction after validation.

The central SQLAlchemy transaction setup binds the effective identifier with `SELECT set_config('app.tenant_id', :tenant_id, true)` on the same connection and before any protected read, write, or flush. The third argument gives the setting `SET LOCAL` semantics. Bind once per outer transaction before savepoints and bind again after any commit, rollback, or retry that starts a new transaction. Split work across tenants into separate transactions. For streaming responses, use a fresh scoped transaction for each bounded unit of database work and release it before waiting on external I/O. Apply the same contract to sessions opened outside the request dependency, including metering, audit writes, and reconciliation. Keep pooled connections free of session-level tenant defaults and check scope reset on reuse. [Database session factory](../../control-plane-api/src/database.py)

| Path | Database privileges |
| --- | --- |
| Tenant API and tenant-scoped workers | Dedicated `NOSUPERUSER`, `NOBYPASSRLS` runtime roles with no ownership, DDL, role-management rights, or membership in elevated roles. `tenant-admin` and tenant-targeted `cpi-admin` work use these roles and the same policies. Keep SQL parameterized. The setting is supplied by trusted application code and RLS addresses missing tenant filters under that model. Arbitrary SQL execution as the runtime role would invalidate that trust assumption. |
| Authorized global operations | Explicit, audited application authorization and separate least-privilege credentials and pools with no `BYPASSRLS`. Allow global discovery, reports, and worker enumeration only through operation-specific read grants and policies or projections. Execute per-tenant mutations under the tenant policy. Give lifecycle and bootstrap operations separate, narrowly granted privileges without general table access for their callers. Audit the actor or service, action, authorized scope, and outcome. |
| Migration and emergency maintenance | A non-login owner and dedicated migration identity handle schema and policy changes. Reserve PostgreSQL superuser and `BYPASSRLS` access for approved operator activities that require it, such as full backups, restore, or reconciliation of unscoped legacy rows. Use isolated credentials, time-bounded access, and audit records. Application deployments receive only the runtime credentials they need. |

### Migration and rollout

1. Inventory the live schema and privileges, including partitions, view owners, routines, workers, and direct SQL callers. Classify legacy nulls, reserved values, orphaned children, and inconsistent references. Backfill in bounded batches from trusted ownership records. Restrict unresolved records to an operator path and reconcile them before granting tenant access. Verify row counts and constraints. Prepare indexes and constraints before enforcement, using online index builds where supported.
2. Introduce transaction binding and the separate database roles before policy activation. Route request and worker sessions through them and apply the tenant lifetime safeguards before the pilot. In staging, run using production-equivalent credentials, migrate the relevant callers, and verify legitimate paths, including bootstrap and authorized global reads. Keep pre-rollout application tenant guards in place throughout.
3. Pilot with `chat_conversations`, `chat_messages`, and `chat_token_usage` as one batch, including streaming, retention, and metering. Before enabling the batch, verify that both API and worker callers use the scoped sessions, and that the chat settings and audit paths still work through their current guards. Install and enable policies atomically with the grant changes after compatible callers are in place. Canary with synthetic tenants in staging, then expand one dependency group at a time after correctness and performance checks pass. Track denied writes, missing context, unexpected empty responses, worker lag, and database latency. Pause expansion on regressions. [Chat routes](../../control-plane-api/src/routers/chat.py) · [Chat metering worker](../../control-plane-api/src/workers/chat_metering_consumer.py)

### Test strategy and rollout gates

Run integration tests against each supported PostgreSQL major version and the deployed pooling mode. Connect as the actual tenant runtime role with two synthetic tenants and omit repository predicates in direct database assertions. Cover reads by ID and list queries, direct child access, joins, insert, update, delete, upsert, tenant reassignment, foreign-key integrity, views, and any partition grants. Verify that absent or empty scope denies database access to tenant rows, that the API rejects invalid claims and ignores untrusted tenant headers, and that same-tenant operations and applicable user-level permissions still work.

Force connection reuse across both tenants and an unscoped transaction after commits, rollbacks, savepoints, and retries. Exercise request authentication, internal workers, streaming, bootstrap, public projections, and admin target and global paths. Include a retained row, a still-valid credential and a delayed job from a previous tenant lifetime. Verify that recreation fails closed when any of them still permits access. Cover nullable and reserved tenant keys, and redacted audit reads with direct access to audit and erasure tables denied. Assert effective grants, ownership, and the absence of role escalation by runtime users. Rehearse upgrading existing data, reverting an enforced batch, and re-enabling it on the same schema. Require the isolation suite and performance checks to pass before each batch expands.

### Follow-up implementation tickets

Each row is a proposed ticket for one pull request. Activate policies only for complete dependency groups after the prerequisite work and checks pass.

| Ticket | Deliverable |
| --- | --- |
| Introduce PostgreSQL runtime roles | Separate role ownership and privileges from migration and approved operational access. Verify grants and credential separation. This follow-up covers tables with separate access privileges, including `access_requests` and `proxy_backends`. |
| Bind tenant scope to transactions | Centralize scope propagation for requests and scoped workers, including transaction restarts and pooled-connection tests. |
| Prepare tenant lifecycle safeguards | Gate slug reuse before the pilot and cover retained rows, credentials, delayed jobs and failed-bootstrap retries. |
| Enable RLS for chat | Pilot on conversations, messages and usage, including streaming and metering. Record the first performance baseline and rehearse rollback. |
| Protect the tenant registry | Apply policies to `tenants` and verify that provisioning and deletion use their dedicated lifecycle operations. |
| Protect identity and subscription data | Cover consumers, credential mappings, SaaS API keys, portal applications, plans, subscriptions, OAuth clients, certificates, and webhook data. |
| Restrict prospect reporting grants | With the owning service, verify read-only access to invites and prospect data for authorized reports and deny access to the tenant runtime role. |
| Protect catalog and gateway data | Cover API and tool catalogs, backend APIs, contracts, MCP server families and their OAuth pending sessions, tenant tool permissions and versions, gateway resources, and deployment and promotion records. Preserve approved discovery and reconciliation through restricted paths. |
| Protect workflows and federation data | Cover onboarding, workflows, federation accounts, and skills. Enforce child and secondary-reference ownership. |
| Protect audit and security data | Cover audit events, deployed chain heads and redacted views, traces, error snapshots, and security records. Validate asynchronous writers, redacted reads during rollback, and operator-only access. |
| Protect metering and budget data | Cover quotas, usage summaries, department budgets, and LLM budgets, providers, and spend events. Verify event ingestion and authorized aggregates. |
| Correct the chat architecture description | Apply the wording proposed in Context to the chat system prompt. |

## Consequences

Tenant isolation remains in effect for ordinary queries when a repository omits a tenant predicate. All protected readers and writers now depend on explicit transaction scope and compatible database privileges. Visibility across tenants becomes an explicit operation with its own grants and audit trail. The rollout must preserve platform functionality such as public discovery and asynchronous processing through those scoped access paths.

### Performance

Expect one context-binding statement per tenant transaction and additional predicate work, especially for parent checks and audit views. Reuse existing tenant-leading indexes where they match filters, joins, or sort order, and index ownership links. Keep predicates indexable and avoid casting or transforming the indexed column. Before and after each batch, compare `EXPLAIN (ANALYZE, BUFFERS)`, p95 and p99 latency, database CPU, pool checkout time, and worker throughput using the runtime roles and representative tenant sizes and skew. Agree on regression thresholds from the baseline before the pilot and pause expansion if a threshold is exceeded.

### Rollback

Stop expansion and isolate affected traffic first. Prefer reverting the application to the last release compatible with enforced RLS. For an availability regression that requires undoing a database batch, drain affected traffic and workers. Apply the tested reverse migration in one transaction to disable RLS for that batch and restore the approved pre-activation grants for the restricted runtime roles. Retain additive indexes, data repairs, tenant lifecycle safeguards, and redacted view protections. Resume only after requests that target another tenant are denied through the previous application guards and restricted projections still expose only their approved rows and columns. Keep affected paths closed during a tenant isolation issue until the boundary is verified. Record any temporary return to application-only enforcement and re-enable RLS after remediation.

## Alternatives considered

- **Application-only filtering.** The gateway and control-plane API tenant checks remain valuable, but database enforcement would still depend on every caller applying its tenant predicates correctly.
- **One PostgreSQL schema or database per tenant.** This provides a different isolation boundary and adds per-tenant provisioning, migration, connection, and fleet maintenance. It would require a separate storage architecture decision.
- **One PostgreSQL login role per tenant.** Database identity could drive policies directly. Provisioning and rotating logins and managing pools per tenant would increase operational cost for the current shared control plane.
