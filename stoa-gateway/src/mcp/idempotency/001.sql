-- Run in one transaction. Never resolve application objects via search_path.
SET LOCAL search_path = pg_catalog;
SELECT pg_catalog.pg_advisory_xact_lock(1937010529::pg_catalog.int4, 1::pg_catalog.int4);

CREATE TABLE IF NOT EXISTS public.stoa_mcp_calls_v1 (
    id pg_catalog.bytea PRIMARY KEY,
    tenant pg_catalog.bytea NOT NULL,
    args pg_catalog.text NOT NULL,
    owner pg_catalog.bytea NOT NULL,
    state pg_catalog.text NOT NULL CHECK (state IN ('reserved', 'dispatched', 'completed', 'uncertain')),
    lease_until pg_catalog.timestamptz NOT NULL,
    expires_at pg_catalog.timestamptz NOT NULL,
    result pg_catalog.bytea CHECK (pg_catalog.octet_length(result) <= 65536)
);
CREATE INDEX IF NOT EXISTS stoa_mcp_calls_tenant_v1 ON public.stoa_mcp_calls_v1 (tenant, expires_at);
CREATE INDEX IF NOT EXISTS stoa_mcp_calls_expiry_v1 ON public.stoa_mcp_calls_v1 (expires_at);

CREATE TABLE IF NOT EXISTS public.stoa_mcp_tenants_v1 (
    tenant pg_catalog.bytea PRIMARY KEY,
    entries pg_catalog.int4 NOT NULL CHECK (entries BETWEEN 0 AND 10000),
    bytes pg_catalog.int8 NOT NULL CHECK (bytes BETWEEN 0 AND 8388608),
    CHECK (entries > 0 OR bytes = 0)
);
CREATE TABLE IF NOT EXISTS public.stoa_mcp_capacity_v1 (
    singleton pg_catalog.bool PRIMARY KEY CHECK (singleton),
    entries pg_catalog.int4 NOT NULL CHECK (entries BETWEEN 0 AND 100000)
);
INSERT INTO public.stoa_mcp_capacity_v1 VALUES (true, 0) ON CONFLICT DO NOTHING;
