// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

use super::*;
use deadpool_postgres::{Manager, Object, Pool};
use tokio::{sync::Semaphore, time::sleep};
use tokio_postgres::{
    config::{ChannelBinding, Host, SslMode, SslNegotiation, TargetSessionAttrs},
    types::{ToSql, Type},
    Row,
};
use tokio_postgres_rustls::MakeRustlsConnect;
use tokio_rustls::rustls::{self, pki_types::pem::PemObject};
use uuid::Uuid;

const SCHEMA: &str = include_str!("001.sql");
const IO_TIMEOUT: Duration = Duration::from_secs(2);
type Result<T> = std::result::Result<T, Refusal>;

fn connection(config: &Config) -> std::result::Result<Manager, &'static str> {
    let url = config
        .idempotency_database_url
        .as_deref()
        .ok_or("postgres requires STOA_IDEMPOTENCY_DATABASE_URL")?;
    let invalid = "invalid STOA_IDEMPOTENCY_DATABASE_URL (expected a PostgreSQL TCP URL)";
    if !url.starts_with("postgres://") && !url.starts_with("postgresql://") {
        return Err(invalid);
    }
    // Normalize only the mode parameter, never credentials or another value.
    let mut normalized = String::new();
    let url = if let Some((base, query)) = url.split_once('?') {
        normalized.push_str(base);
        let mut mode = false;
        for (i, pair) in query.split('&').enumerate() {
            normalized.push(if i == 0 { '?' } else { '&' });
            let (name, value) = pair.split_once('=').ok_or(invalid)?;
            if name.contains('%') {
                return Err(invalid);
            }
            if name == "sslmode" {
                if mode {
                    return Err(invalid);
                }
                mode = true;
                if value == "verify-full" {
                    normalized.push_str("sslmode=require");
                    continue;
                }
            }
            normalized.push_str(pair);
        }
        normalized.as_str()
    } else {
        url
    };
    let mut pg = url.parse::<tokio_postgres::Config>().map_err(|_| invalid)?;
    if !matches!(pg.get_hosts(), [Host::Tcp(host)] if !host.is_empty())
        || pg.get_options().is_some()
        || pg.get_ports().len() > 1
        || pg.get_ports().contains(&0)
        || pg.get_hostaddrs().len() > 1
        || pg.get_ssl_negotiation() == SslNegotiation::Direct
        || pg.get_target_session_attrs() == TargetSessionAttrs::ReadOnly
        || (pg.get_ssl_mode() == SslMode::Disable
            && pg.get_channel_binding() == ChannelBinding::Require)
    {
        return Err(invalid);
    }
    pg.connect_timeout(IO_TIMEOUT)
        .keepalives(true)
        .keepalives_idle(Duration::from_secs(30));
    if pg.get_ssl_mode() == SslMode::Disable {
        if config.idempotency_ca_file.is_some() {
            return Err("STOA_IDEMPOTENCY_CA_FILE requires TLS");
        }
        return Ok(Manager::new(pg, tokio_postgres::NoTls));
    }
    // Upgrade the driver's default 'prefer' to verified TLS.
    pg.ssl_mode(SslMode::Require);
    let mut roots = rustls::RootCertStore::empty();
    if let Some(path) = &config.idempotency_ca_file {
        let invalid = "STOA_IDEMPOTENCY_CA_FILE must contain readable PEM CA certificates";
        for cert in rustls::pki_types::CertificateDer::pem_file_iter(path).map_err(|_| invalid)? {
            roots.add(cert.map_err(|_| invalid)?).map_err(|_| invalid)?;
        }
        if roots.is_empty() {
            return Err(invalid);
        }
    } else {
        roots.extend(webpki_roots::TLS_SERVER_ROOTS.iter().cloned());
    }
    let tls = rustls::ClientConfig::builder_with_provider(Arc::new(
        rustls::crypto::ring::default_provider(),
    ))
    .with_safe_default_protocol_versions()
    .map_err(|_| "invalid TLS versions")?
    .with_root_certificates(roots)
    .with_no_client_auth();
    Ok(Manager::new(pg, MakeRustlsConnect::new(tls)))
}

// Only return a connection to deadpool after a confirmed commit or rollback.
// Dropping an unfinished transaction (including timeout/cancellation during
// BEGIN or COMMIT) closes its socket instead of recycling session state.
struct Tx(Option<Object>, #[cfg(test)] String);

impl Drop for Tx {
    fn drop(&mut self) {
        if let Some(client) = self.0.take() {
            drop(Object::take(client));
        }
    }
}

impl Tx {
    async fn batch(&self, sql: &str) -> Result<()> {
        #[cfg(test)]
        let sql = &sql.replace("public.", &format!("{}.", self.1));
        self.0
            .as_ref()
            .ok_or(UNAVAILABLE)?
            .batch_execute(sql)
            .await
            .map_err(|_| UNAVAILABLE)
    }

    // Unnamed extended queries work with transaction pooling and do not log binds.
    async fn query(&self, sql: &str, params: &[(&(dyn ToSql + Sync), Type)]) -> Result<Vec<Row>> {
        #[cfg(test)]
        let sql = &sql.replace("public.", &format!("{}.", self.1));
        self.0
            .as_ref()
            .ok_or(UNAVAILABLE)?
            .query_typed(sql, params)
            .await
            .map_err(|_| UNAVAILABLE)
    }

    async fn finish(mut self, commit: bool) -> Result<()> {
        self.batch(if commit { "COMMIT" } else { "ROLLBACK" })
            .await?;
        self.0.take();
        Ok(())
    }
}

// Two independent admission queues share one pool. Only five of eight
// connections can be used by lookups (including polls and maintenance).
// Waiting for a tenant permit never consumes a pool or global permit.
struct Lane {
    permits: Semaphore,
    queue: Semaphore,
    per_tenant: usize,
    tenants: Mutex<HashMap<Key, TenantQueue>>,
}

struct TenantQueue {
    permits: Arc<Semaphore>,
    users: usize,
}

struct Ticket<'a> {
    lane: &'a Lane,
    key: Key,
    permits: Arc<Semaphore>,
}

impl Lane {
    fn new(capacity: usize, queue: usize, per_tenant: usize) -> Self {
        Self {
            permits: Semaphore::new(capacity),
            queue: Semaphore::new(queue),
            per_tenant,
            tenants: Mutex::default(),
        }
    }

    fn ticket(&self, key: Key) -> Result<Ticket<'_>> {
        let mut tenants = self.tenants.lock();
        let queue = tenants.entry(key).or_insert_with(|| TenantQueue {
            permits: Arc::new(Semaphore::new(2)),
            users: 0,
        });
        if queue.users >= self.per_tenant {
            return Err(UNAVAILABLE);
        }
        queue.users += 1;
        Ok(Ticket {
            lane: self,
            key,
            permits: queue.permits.clone(),
        })
    }
}

impl Drop for Ticket<'_> {
    fn drop(&mut self) {
        let mut tenants = self.lane.tenants.lock();
        // Count ticket drops under the same lock as insertion, including cancellation.
        if let Some(queue) = tenants.get_mut(&self.key) {
            queue.users -= 1;
            if queue.users == 0 {
                tenants.remove(&self.key);
            }
        }
    }
}

pub(super) struct Database {
    pool: Pool,
    retention: i32,
    lease: i32,
    pub(super) waiters: Mutex<Waiters>,
    lookups: Lane,
    owners: Lane,
    ready: tokio::sync::OnceCell<()>,
    #[cfg(test)]
    schema: String,
}

impl Database {
    pub(super) fn build(config: &Config) -> std::result::Result<Self, &'static str> {
        let pool = Pool::builder(connection(config)?)
            .max_size(8)
            .build()
            .map_err(|_| "cannot build idempotency pool")?;
        Ok(Self {
            pool,
            retention: config.idempotency_retention_secs as i32,
            lease: 30,
            waiters: Mutex::default(),
            // Leave room for initial requests alongside all admitted polls.
            lookups: Lane::new(5, 2 * TOTAL_WAITERS, 2 * TENANT_WAITERS),
            // Each reservation may have a heartbeat and one transition pending.
            owners: Lane::new(3, 2 * MAX_ENTRIES, 2 * TENANT_ENTRIES),
            ready: tokio::sync::OnceCell::new(),
            #[cfg(test)]
            schema: "public".into(),
        })
    }

    pub(super) fn start_maintenance(self: &Arc<Self>) {
        let weak = Arc::downgrade(self);
        if let Ok(runtime) = tokio::runtime::Handle::try_current() {
            runtime.spawn(async move {
                while let Some(db) = weak.upgrade() {
                    let delay = match db.purge().await {
                        Ok(512) => Duration::from_millis(25),
                        Ok(_) => Duration::from_secs(10),
                        Err(_) => {
                            tracing::warn!("MCP idempotency store unavailable during maintenance");
                            Duration::from_secs(10)
                        }
                    };
                    drop(db);
                    sleep(delay).await;
                }
            });
        }
    }

    async fn begin(&self) -> Result<Tx> {
        let client = self.pool.get().await.map_err(|_| UNAVAILABLE)?;
        let tx = Tx(
            Some(client),
            #[cfg(test)]
            self.schema.clone(),
        );
        tx.batch(
            "BEGIN ISOLATION LEVEL READ COMMITTED;
                  SET LOCAL statement_timeout = '1500ms';
                  SET LOCAL idle_in_transaction_session_timeout = '3s';
                  SET LOCAL synchronous_commit = on;
                  SET LOCAL search_path = pg_catalog",
        )
        .await?;
        Ok(tx)
    }

    async fn initialize(&self) -> Result<()> {
        self.ready
            .get_or_try_init(|| async {
                let tx = self.begin().await?;
                // A pre-provisioned runtime role needs no CREATE or DDL rights.
                let rows = tx.query(
                    "SELECT pg_catalog.to_regclass('public.stoa_mcp_calls_v1'::pg_catalog.text) IS NULL,
                            pg_catalog.to_regclass('public.stoa_mcp_capacity_v1'::pg_catalog.text) IS NULL,
                            pg_catalog.to_regclass('public.stoa_mcp_tenants_v1'::pg_catalog.text) IS NULL",
                    &[],
                ).await?;
                let row = rows.first().ok_or(UNAVAILABLE)?;
                match (column(row, 0)?, column(row, 1)?, column(row, 2)?) {
                    (true, true, true) => tx.batch(SCHEMA).await?,
                    (false, false, false) => (),
                    _ => return Err(UNAVAILABLE), // partial or obsolete schema
                }
                // Refuse drift even on a new key, before its first side effect.
                tx.query(
                    "SELECT 1 FROM public.stoa_mcp_capacity_v1 WHERE singleton AND entries >= 0
                     AND NOT EXISTS (
                       SELECT FROM (VALUES
                         ('public.stoa_mcp_calls_v1','id','bytea',true),
                         ('public.stoa_mcp_calls_v1','tenant','bytea',true),
                         ('public.stoa_mcp_calls_v1','owner','bytea',true),
                         ('public.stoa_mcp_calls_v1','args','text',true),
                         ('public.stoa_mcp_calls_v1','state','text',true),
                         ('public.stoa_mcp_calls_v1','result','bytea',false),
                         ('public.stoa_mcp_calls_v1','lease_until','timestamptz',true),
                         ('public.stoa_mcp_calls_v1','expires_at','timestamptz',true),
                         ('public.stoa_mcp_tenants_v1','tenant','bytea',true),
                         ('public.stoa_mcp_tenants_v1','entries','int4',true),
                         ('public.stoa_mcp_tenants_v1','bytes','int8',true),
                         ('public.stoa_mcp_capacity_v1','singleton','bool',true),
                         ('public.stoa_mcp_capacity_v1','entries','int4',true)
                       ) AS expected(tbl,col,typ,required)
                       LEFT JOIN pg_catalog.pg_attribute a ON a.attrelid=pg_catalog.to_regclass(tbl)
                         AND a.attname=col AND a.atttypid=pg_catalog.to_regtype('pg_catalog.' || typ)
                         AND a.attnotnull=required AND NOT a.attisdropped
                       WHERE a.attnum IS NULL)",
                    &[],
                ).await?.first().ok_or(UNAVAILABLE)?;
                tx.finish(true).await
            })
            .await
            .map(|_| ())
    }

    async fn run<T>(
        &self,
        lane: &Lane,
        tenant: Key,
        op: impl AsyncFnOnce(&Tx) -> Result<T>,
    ) -> Result<T> {
        timeout(IO_TIMEOUT, async {
            let _queued = lane.queue.try_acquire().map_err(|_| UNAVAILABLE)?;
            let ticket = lane.ticket(tenant)?;
            let _tenant = ticket.permits.acquire().await.map_err(|_| UNAVAILABLE)?;
            let _global = lane.permits.acquire().await.map_err(|_| UNAVAILABLE)?;
            self.initialize().await?;
            let tx = self.begin().await?;
            let result = op(&tx).await;
            tx.finish(result.is_ok()).await?;
            result
        })
        .await
        .map_err(|_| UNAVAILABLE)?
    }

    async fn purge(&self) -> Result<i64> {
        self.run(&self.lookups, [0; 32], async |tx| {
            Self::remove(tx, None, None).await
        })
        .await
    }

    // All writers lock calls first, then tenant counters (in byte order), then
    // global capacity. No transaction takes a new call lock after a counter.
    async fn remove(tx: &Tx, expired_tenant: Option<Key>, release: Option<Call>) -> Result<i64> {
        let tenant = expired_tenant.as_ref().map(Key::as_slice);
        let id = release.as_ref().map(|c| c.id.as_slice());
        let owner = release.as_ref().map(|c| c.owner.as_bytes().as_slice());
        let rows = tx
            .query(
                "WITH victims AS (
                SELECT id FROM public.stoa_mcp_calls_v1
                WHERE ($1 IS NULL AND expires_at <= pg_catalog.statement_timestamp()
                       AND ($3 IS NULL OR tenant=$3))
                   OR (id=$1 AND owner=$2 AND state='reserved')
                ORDER BY expires_at LIMIT 512 FOR UPDATE SKIP LOCKED
            ), removed AS (
                DELETE FROM public.stoa_mcp_calls_v1 c USING victims v
                WHERE c.id=v.id RETURNING c.tenant, pg_catalog.octet_length(c.result) AS size
            ), totals AS (
                SELECT tenant,pg_catalog.count(*) AS n,coalesce(pg_catalog.sum(size),0) AS bytes
                FROM removed GROUP BY tenant
            ), locked AS MATERIALIZED (
                SELECT d.* FROM public.stoa_mcp_tenants_v1 t JOIN totals d USING(tenant)
                ORDER BY t.tenant FOR UPDATE OF t
            ), adjusted AS (
                UPDATE public.stoa_mcp_tenants_v1 t SET entries=t.entries-l.n,bytes=t.bytes-l.bytes
                FROM locked l WHERE t.tenant=l.tenant RETURNING t.tenant,t.entries,t.bytes,l.n
            )
            SELECT (SELECT pg_catalog.count(*) FROM removed),
                   (SELECT pg_catalog.sum(n)::pg_catalog.int8 FROM adjusted),
                   ARRAY(SELECT tenant FROM adjusted WHERE entries=0 AND bytes=0)",
                &[
                    (&id, Type::BYTEA),
                    (&owner, Type::BYTEA),
                    (&tenant, Type::BYTEA),
                ],
            )
            .await?;
        let row = rows.first().ok_or(UNAVAILABLE)?;
        let removed: i64 = column(row, 0)?;
        if removed == 0 {
            return Ok(0);
        }
        if column::<i64>(row, 1)? != removed {
            return Err(UNAVAILABLE);
        }
        let empty: Vec<Vec<u8>> = column(row, 2)?;
        if !empty.is_empty() {
            tx.query(
                "DELETE FROM public.stoa_mcp_tenants_v1 WHERE tenant=ANY($1) AND entries=0",
                &[(&empty, Type::BYTEA_ARRAY)],
            )
            .await?;
        }
        tx.query(
            "UPDATE public.stoa_mcp_capacity_v1 SET entries=entries-$1 WHERE singleton RETURNING 1",
            &[(&removed, Type::INT8)],
        )
        .await?
        .first()
        .ok_or(UNAVAILABLE)?;
        Ok(removed)
    }

    async fn acquire_once(
        &self,
        call: &Call,
        args: &str,
        polling: bool,
    ) -> Result<Option<Outcome>> {
        let mut retried_insert = false;
        let mut purged = false;
        loop {
            let result = self
                .run(&self.lookups, call.tenant, async |tx| {
                    self.lookup(tx, call, args, polling).await
                })
                .await;
            match result {
                Ok(Some(Outcome::Released)) if !polling && !retried_insert => retried_insert = true,
                Err(FULL) if !purged => {
                    // Roll back the failed insert before locking purge victims.
                    self.run(&self.lookups, call.tenant, async |tx| {
                        Self::remove(tx, Some(call.tenant), None).await
                    })
                    .await?;
                    self.run(&self.lookups, call.tenant, async |tx| {
                        Self::remove(tx, None, None).await
                    })
                    .await?;
                    purged = true;
                }
                other => return other,
            }
        }
    }

    async fn lookup(
        &self,
        tx: &Tx,
        call: &Call,
        args: &str,
        polling: bool,
    ) -> Result<Option<Outcome>> {
        let id = call.id.as_slice();
        let tenant = call.tenant.as_slice();
        let params: &[(&(dyn ToSql + Sync), Type)] = &[
            (&id, Type::BYTEA),
            (&call.owner.as_bytes().as_slice(), Type::BYTEA),
            (&args, Type::TEXT),
            (&self.lease, Type::INT4),
            (&self.retention, Type::INT4),
            (&tenant, Type::BYTEA),
        ];
        if !polling {
            let inserted = tx
                .query(
                    "INSERT INTO public.stoa_mcp_calls_v1
                (id, owner, args, tenant, state, lease_until, expires_at)
                VALUES ($1,$2,$3,$6,'reserved',
                    pg_catalog.clock_timestamp() + $4 * '1 second'::pg_catalog.interval,
                    pg_catalog.clock_timestamp() + ($4+$5) * '1 second'::pg_catalog.interval)
                ON CONFLICT (id) DO NOTHING RETURNING 1",
                    params,
                )
                .await?;
            if !inserted.is_empty() {
                tx.query(
                    "INSERT INTO public.stoa_mcp_tenants_v1 AS t VALUES ($1,1,0)
                     ON CONFLICT (tenant) DO UPDATE SET entries=t.entries+1
                     WHERE t.entries < $2 RETURNING 1",
                    &[
                        (&tenant, Type::BYTEA),
                        (&(TENANT_ENTRIES as i32), Type::INT4),
                    ],
                )
                .await?
                .first()
                .ok_or(FULL)?;
                let rows = tx
                    .query(
                        "UPDATE public.stoa_mcp_capacity_v1 SET entries=entries+1
                     WHERE singleton AND entries < $1 RETURNING 1",
                        &[(&(MAX_ENTRIES as i32), Type::INT4)],
                    )
                    .await?;
                if rows.is_empty() {
                    tx.query(
                        "SELECT 1 FROM public.stoa_mcp_capacity_v1 WHERE singleton",
                        &[],
                    )
                    .await?
                    .first()
                    .ok_or(UNAVAILABLE)?;
                    return Err(FULL);
                }
                return Ok(None);
            }
        }
        let rows = tx
            .query(
                "SELECT args,state,result,lease_until <= pg_catalog.clock_timestamp(),
                    expires_at <= pg_catalog.clock_timestamp(), tenant,owner
             FROM public.stoa_mcp_calls_v1 WHERE id=$1 FOR UPDATE",
                &params[..1],
            )
            .await?;
        let Some(row) = rows.first() else {
            return Ok(Some(Outcome::Released));
        };
        let bound: &str = column(row, 0)?;
        let state: &str = column(row, 1)?;
        let result: Option<&[u8]> = column(row, 2)?;
        let stale: bool = column(row, 3)?;
        let expired: bool = column(row, 4)?;
        if column::<&[u8]>(row, 5)? != tenant
            || column::<&[u8]>(row, 6)?.len() != 16
            || !matches!(state, "reserved" | "dispatched" | "completed" | "uncertain")
            || (state != "completed" && result.is_some())
        {
            return Err(UNAVAILABLE);
        }
        if expired && polling {
            return Ok(Some(Outcome::Released));
        }
        if !expired && bound != args {
            return Err(CONFLICT);
        }
        if expired || (state == "reserved" && stale) {
            if let Some(bytes) = result {
                tx.query(
                    "UPDATE public.stoa_mcp_tenants_v1 SET bytes=bytes-$2 WHERE tenant=$1 RETURNING 1",
                    &[(&tenant, Type::BYTEA), (&(bytes.len() as i64), Type::INT8)],
                ).await?.first().ok_or(UNAVAILABLE)?;
            }
            tx.query(
                "UPDATE public.stoa_mcp_calls_v1 SET owner=$2,args=$3,state='reserved',
                 result=NULL,lease_until=pg_catalog.clock_timestamp()+$4 * '1 second'::pg_catalog.interval,
                 expires_at=pg_catalog.clock_timestamp()+($4+$5) * '1 second'::pg_catalog.interval
                 WHERE id=$1 RETURNING 1",
                &params[..5],
            ).await?.first().ok_or(UNAVAILABLE)?;
            return Ok(None);
        }
        Ok(Some(match state {
            "completed" => Outcome::Completed(result.map(decode_result).transpose()?),
            "uncertain" => Outcome::Uncertain,
            "dispatched" if stale => Outcome::Uncertain,
            "reserved" | "dispatched" => Outcome::InFlight,
            _ => return Err(UNAVAILABLE),
        }))
    }

    pub(super) async fn acquire(
        self: &Arc<Self>,
        id: Key,
        tenant: Key,
        args: &str,
    ) -> Result<Lookup<'_>> {
        let call = Call {
            id,
            tenant,
            owner: Uuid::new_v4(),
        };
        let mut outcome = self.acquire_once(&call, args, false).await?;
        if matches!(outcome, Some(Outcome::InFlight)) {
            let _slot = Waiter::new(&self.waiters, id, tenant)?;
            outcome = timeout(Duration::from_secs(120), async {
                let mut delay = Duration::from_millis(40);
                loop {
                    sleep(delay).await;
                    let result = self.acquire_once(&call, args, true).await?;
                    if !matches!(result, Some(Outcome::InFlight)) {
                        return Ok(result);
                    }
                    delay = (delay * 2).min(Duration::from_secs(1));
                }
            })
            .await
            .map_err(|_| IN_PROGRESS)??;
        }
        match outcome {
            Some(outcome) => outcome.lookup(),
            None => Ok(Lookup::New(Reservation::Postgres(Guard::new(
                self.clone(),
                call,
            )))),
        }
    }

    async fn extend(&self, call: Call, dispatch: bool) -> Result<bool> {
        self.run(&self.owners, call.tenant, async |tx| {
            // Evaluate lease validity after any wait for a competing row lock.
            tx.query(
                "SELECT 1 FROM public.stoa_mcp_calls_v1 WHERE id=$1 FOR UPDATE",
                &[(&call.id.as_slice(), Type::BYTEA)],
            )
            .await?;
            let rows = tx
                .query(
                    "UPDATE public.stoa_mcp_calls_v1 SET
                state = CASE WHEN $3 THEN 'dispatched' ELSE state END,
                lease_until = pg_catalog.clock_timestamp()+$4 * '1 second'::pg_catalog.interval,
                expires_at = pg_catalog.clock_timestamp()+($4+$5) * '1 second'::pg_catalog.interval
                WHERE id=$1 AND owner=$2 AND lease_until > pg_catalog.clock_timestamp()
                AND (state='reserved' OR (NOT $3 AND state='dispatched')) RETURNING 1",
                    &[
                        (&call.id.as_slice(), Type::BYTEA),
                        (&call.owner.as_bytes().as_slice(), Type::BYTEA),
                        (&dispatch, Type::BOOL),
                        (&self.lease, Type::INT4),
                        (&self.retention, Type::INT4),
                    ],
                )
                .await?;
            Ok(rows.len() == 1)
        })
        .await
    }

    async fn finish(&self, call: Call, result: Option<&[u8]>) -> Result<()> {
        // Never start a purge while holding the dispatcher's counter locks.
        let saved = self.save(call, result, false).await;
        if saved != Err(FULL) {
            return saved;
        }
        self.run(&self.owners, call.tenant, async |tx| {
            Self::remove(tx, Some(call.tenant), None).await
        })
        .await?;
        self.save(call, result, true).await
    }

    async fn save(&self, call: Call, result: Option<&[u8]>, purged: bool) -> Result<()> {
        self.run(&self.owners, call.tenant, async |tx| {
            let id = call.id.as_slice();
            let owner = call.owner.as_bytes().as_slice();
            let tenant = call.tenant.as_slice();
            // The token still fences late completions after lease expiry.
            tx.query(
                "SELECT 1 FROM public.stoa_mcp_calls_v1
                 WHERE id=$1 AND owner=$2 AND tenant=$3 AND state='dispatched'
                 AND result IS NULL FOR UPDATE",
                &[(&id, Type::BYTEA), (&owner, Type::BYTEA), (&tenant, Type::BYTEA)],
            ).await?.first().ok_or(UNAVAILABLE)?;
            let size = result.map_or(0, |bytes| bytes.len() as i64);
            let rows = tx.query(
                "SELECT bytes FROM public.stoa_mcp_tenants_v1 WHERE tenant=$1 FOR UPDATE",
                &[(&tenant, Type::BYTEA)],
            ).await?;
            let used: i64 = column(rows.first().ok_or(UNAVAILABLE)?,0)?;
            let result = if used.checked_add(size).ok_or(UNAVAILABLE)? <= TENANT_BYTES as i64 {
                if size > 0 {
                    tx.query(
                        "UPDATE public.stoa_mcp_tenants_v1 SET bytes=bytes+$2 WHERE tenant=$1 RETURNING 1",
                        &[(&tenant, Type::BYTEA), (&size, Type::INT8)],
                    ).await?.first().ok_or(UNAVAILABLE)?;
                }
                result
            } else if purged {
                None
            } else {
                return Err(FULL);
            };
            tx.query(
                "UPDATE public.stoa_mcp_calls_v1 SET state='completed',
                 expires_at=pg_catalog.clock_timestamp()+$2 * '1 second'::pg_catalog.interval,
                 result=$3 WHERE id=$1 RETURNING 1",
                &[(&id, Type::BYTEA), (&self.retention, Type::INT4), (&result, Type::BYTEA)],
            ).await?.first().ok_or(UNAVAILABLE)?;
            Ok(())
        }).await
    }

    async fn abandon(&self, call: Call) -> Result<()> {
        self.run(&self.owners, call.tenant, async |tx| {
            let params: &[(&(dyn ToSql + Sync), Type)] = &[
                (&call.id.as_slice(), Type::BYTEA),
                (&call.owner.as_bytes().as_slice(), Type::BYTEA),
                (&self.retention, Type::INT4),
            ];
            let rows = tx.query(
                "SELECT state FROM public.stoa_mcp_calls_v1 WHERE id=$1 AND owner=$2 FOR UPDATE",
                &params[..2],
            ).await?;
            if let Some(row) = rows.first() {
                match column::<&str>(row, 0)? {
                    "reserved" => {
                        Self::remove(tx, None, Some(call)).await?;
                    }
                    "dispatched" => {
                        tx.query(
                            "UPDATE public.stoa_mcp_calls_v1 SET state='uncertain',
                             expires_at=pg_catalog.clock_timestamp()+$3 * '1 second'::pg_catalog.interval
                             WHERE id=$1 AND owner=$2 AND state='dispatched'",
                            params,
                        ).await?;
                    }
                    "completed" | "uncertain" => (),
                    _ => return Err(UNAVAILABLE),
                }
            }
            Ok(())
        }).await
    }
}

fn column<'a, T: tokio_postgres::types::FromSql<'a>>(row: &'a Row, index: usize) -> Result<T> {
    row.try_get(index).map_err(|_| UNAVAILABLE)
}

fn decode_result(bytes: &[u8]) -> Result<(StatusCode, Arc<ToolsCallResponse>)> {
    if bytes.len() > MAX_RESULT {
        return Err(UNAVAILABLE);
    }
    let (code, body): (u16, ToolsCallResponse) =
        serde_json::from_slice(bytes).map_err(|_| UNAVAILABLE)?;
    let status = match code {
        200 => StatusCode::OK,
        500 => StatusCode::INTERNAL_SERVER_ERROR,
        _ => return Err(UNAVAILABLE),
    };
    Ok((status, Arc::new(body)))
}

#[derive(Clone, Copy)]
struct Call {
    id: Key,
    tenant: Key,
    owner: Uuid,
}

pub(in crate::mcp) struct Guard {
    db: Arc<Database>,
    call: Call,
    heartbeat: tokio::task::JoinHandle<()>,
    completed: bool,
}

impl Guard {
    fn new(db: Arc<Database>, call: Call) -> Self {
        let renew = db.clone();
        let heartbeat = tokio::spawn(async move {
            loop {
                sleep(Duration::from_millis(renew.lease as u64 * 333)).await;
                match renew.extend(call, false).await {
                    Ok(true) => {}
                    Ok(false) => break,
                    Err(_) => tracing::warn!("Failed to renew MCP idempotency lease"),
                }
            }
        });
        Self {
            db,
            call,
            heartbeat,
            completed: false,
        }
    }

    pub(super) async fn dispatch(&mut self) -> Result<()> {
        if self.db.extend(self.call, true).await? {
            Ok(())
        } else {
            Err(UNAVAILABLE)
        }
    }

    pub(super) async fn complete(mut self, result: Option<&[u8]>) {
        for delay in [0, 50, 150] {
            if delay > 0 {
                sleep(Duration::from_millis(delay)).await;
            }
            if self.db.finish(self.call, result).await.is_ok() {
                self.completed = true;
                return;
            }
        }
        tracing::error!("Failed to persist MCP idempotency result after dispatch");
    }
}

impl Drop for Guard {
    fn drop(&mut self) {
        self.heartbeat.abort();
        if !self.completed {
            // Shutdown may discard the task. The database lease fences stale owners.
            if let Ok(runtime) = tokio::runtime::Handle::try_current() {
                let db = self.db.clone();
                let call = self.call;
                runtime.spawn(async move {
                    if db.abandon(call).await.is_err() {
                        tracing::warn!("MCP idempotency cleanup failed, awaiting lease expiry");
                    }
                });
            }
        }
    }
}

#[cfg(test)]
pub(super) mod tests;
