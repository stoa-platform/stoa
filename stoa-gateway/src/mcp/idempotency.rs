// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

//! Shared validation and guard lifecycle for keyed tool calls.

mod postgres;

#[cfg(test)]
pub(super) use postgres::tests::Sandbox;

use crate::config::Config;

use super::{
    handlers::ToolsCallResponse,
    tools::{ToolContext, ToolError, ToolResult},
};
use crate::mcp::strict::ToolArguments;
use axum::http::{HeaderMap, StatusCode};
use parking_lot::Mutex;
use sha2::{Digest, Sha256};
use std::collections::{HashMap, VecDeque};
use std::sync::Arc;
use tokio::{
    sync::watch,
    time::{timeout, Duration, Instant},
};

pub(super) const HEADER: &str = "idempotency-key";

const MAX_WAITERS: usize = 16;
const TENANT_WAITERS: usize = 64;
const TOTAL_WAITERS: usize = 512;
const MAX_ENTRIES: usize = 100_000;
const TENANT_ENTRIES: usize = 10_000;
const TENANT_BYTES: usize = 8 * 1024 * 1024;
const MAX_RESULT: usize = 64 * 1024;
const MIN_RETENTION_SECS: u64 = 600;

// HTTP timeouts cover individual requests, not a whole composition. Even if
// renewals stop at dispatch, leave half the minimum retention as margin.
pub(super) async fn bounded_postgres_execution(
    execution: impl std::future::Future<Output = Result<ToolResult, ToolError>>,
) -> Result<ToolResult, ToolError> {
    timeout(Duration::from_secs(MIN_RETENTION_SECS / 2), execution)
        .await
        .unwrap_or_else(|_| {
            Err(ToolError::UpstreamUnavailable(
                "Tool execution timed out".into(),
            ))
        })
}

type Key = [u8; 32];
pub(super) type Refusal = (&'static str, StatusCode, &'static str);
#[derive(Clone, Copy)]
pub(super) struct Refused(pub &'static str);

const NOT_CONFIGURED: Refusal = (
    "idempotency_not_configured",
    StatusCode::SERVICE_UNAVAILABLE,
    "Idempotency store not configured",
);
const UNAVAILABLE: Refusal = (
    "idempotency_unavailable",
    StatusCode::SERVICE_UNAVAILABLE,
    "Idempotency store unavailable",
);
const FULL: Refusal = (
    "idempotency_store_full",
    StatusCode::SERVICE_UNAVAILABLE,
    "Idempotency store full",
);
const CONFLICT: Refusal = (
    "idempotency_key_conflict",
    StatusCode::CONFLICT,
    "Idempotency key already used with different arguments",
);
const IN_PROGRESS: Refusal = (
    "idempotency_in_progress",
    StatusCode::CONFLICT,
    "Call still in progress",
);
const INVALID: Refusal = (
    "idempotency_key_invalid",
    StatusCode::BAD_REQUEST,
    "Invalid Idempotency-Key header",
);
const HASH_ERROR: Refusal = (
    "idempotency_hash_failed",
    StatusCode::BAD_REQUEST,
    "Cannot hash tool call",
);

pub(crate) struct Store(
    Backend,
    #[cfg(test)] pub(super) std::sync::atomic::AtomicUsize,
);

enum Backend {
    Unconfigured,
    Memory(Box<Memory>),
    Postgres(Arc<postgres::Database>),
}

#[derive(Default)]
struct Waiters {
    keys: HashMap<Key, usize>,
    tenants: HashMap<Key, usize>,
    total: usize,
}

struct Waiter<'a> {
    counts: &'a Mutex<Waiters>,
    id: Key,
    tenant: Key,
}

impl<'a> Waiter<'a> {
    fn new(counts: &'a Mutex<Waiters>, id: Key, tenant: Key) -> Result<Self, Refusal> {
        let mut w = counts.lock();
        if w.total >= TOTAL_WAITERS
            || w.tenants.get(&tenant).copied().unwrap_or_default() >= TENANT_WAITERS
            || w.keys.get(&id).copied().unwrap_or_default() >= MAX_WAITERS
        {
            return Err(IN_PROGRESS);
        }
        w.total += 1;
        *w.keys.entry(id).or_default() += 1;
        *w.tenants.entry(tenant).or_default() += 1;
        Ok(Self { counts, id, tenant })
    }
}

impl Drop for Waiter<'_> {
    fn drop(&mut self) {
        fn release(map: &mut HashMap<Key, usize>, key: Key) {
            if let std::collections::hash_map::Entry::Occupied(mut count) = map.entry(key) {
                *count.get_mut() -= 1;
                if *count.get() == 0 {
                    count.remove();
                }
            }
        }
        let mut w = self.counts.lock();
        w.total -= 1;
        release(&mut w.keys, self.id);
        release(&mut w.tenants, self.tenant);
    }
}

struct Memory {
    waiters: Mutex<Waiters>,
    inner: Mutex<Inner>,
    retention: Duration,
}

pub(crate) fn validate(config: &Config) -> Result<(), &'static str> {
    Store::build(config).map(drop)
}

#[derive(Default)]
struct Inner {
    entries: HashMap<Key, Entry>,
    tenants: HashMap<Key, Usage>,
    // Only finished entries expire, in completion order.
    expiry: VecDeque<(Instant, Key)>,
}

#[derive(Default)]
struct Usage {
    count: usize,
    bytes: usize,
}

struct Entry {
    tenant: Key,
    args: String,
    bytes: usize,
    state: watch::Sender<Outcome>,
}

#[derive(Clone)]
enum Outcome {
    InFlight,
    Completed(Option<(StatusCode, Arc<ToolsCallResponse>)>),
    Uncertain,
    Released,
}

pub(super) enum Lookup<'a> {
    New(Reservation<'a>),
    Replay(StatusCode, Arc<ToolsCallResponse>),
}

impl Inner {
    fn remove(&mut self, key: &Key) {
        if let Some(entry) = self.entries.remove(key) {
            let usage = self
                .tenants
                .get_mut(&entry.tenant)
                .expect("reserved tenant");
            usage.count -= 1;
            usage.bytes -= entry.bytes;
            if usage.count == 0 {
                self.tenants.remove(&entry.tenant);
            }
        }
    }
}

impl Store {
    fn build(config: &Config) -> Result<Self, &'static str> {
        if !(MIN_RETENTION_SECS..=2_592_000).contains(&config.idempotency_retention_secs) {
            return Err("STOA_IDEMPOTENCY_RETENTION_SECS must be between 600 and 2592000");
        }
        let backend = match config.idempotency_store.as_deref() {
            Some("postgres") => Backend::Postgres(Arc::new(postgres::Database::build(config)?)),
            None | Some("memory")
                if config.idempotency_database_url.is_some()
                    || config.idempotency_ca_file.is_some() =>
            {
                return Err("database URL and CA require STOA_IDEMPOTENCY_STORE=postgres");
            }
            Some("memory") => Backend::Memory(Box::new(Memory {
                waiters: Mutex::default(),
                inner: Mutex::default(),
                retention: Duration::from_secs(config.idempotency_retention_secs),
            })),
            None => Backend::Unconfigured,
            _ => return Err("STOA_IDEMPOTENCY_STORE must be postgres, memory or unset"),
        };
        Ok(Self(
            backend,
            #[cfg(test)]
            Default::default(),
        ))
    }

    pub(crate) fn new(config: &Config) -> Result<Self, &'static str> {
        let store = Self::build(config)?;
        match &store.0 {
            Backend::Memory(_) => tracing::warn!(
                "In-memory MCP idempotency is single-replica only and lost on restart"
            ),
            Backend::Postgres(db) => db.start_maintenance(),
            Backend::Unconfigured => {}
        }
        Ok(store)
    }

    #[cfg(test)]
    fn memory() -> Self {
        Self::new(&Config {
            idempotency_store: Some("memory".into()),
            ..Config::default()
        })
        .unwrap()
    }

    pub(super) async fn acquire(
        &self,
        headers: &HeaderMap,
        ctx: &ToolContext,
        tool: &str,
        arguments: &ToolArguments,
    ) -> Result<Lookup<'_>, Refusal> {
        #[cfg(test)]
        self.1.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let mut keys = headers.get_all(HEADER).iter();
        let raw = keys.next().ok_or(INVALID)?.as_bytes();
        if keys.next().is_some()
            || !(1..=256).contains(&raw.len())
            || !raw.iter().all(u8::is_ascii_graphic)
        {
            return Err(INVALID);
        }
        let key = std::str::from_utf8(raw).map_err(|_| INVALID)?;
        if matches!(ctx.consumer_id.trim(), "" | "unknown")
            || ctx.user_id.as_deref().is_none_or(|id| id.trim().is_empty())
        {
            return Err((
                "idempotency_identity_incomplete",
                StatusCode::BAD_REQUEST,
                "Identity required for deduplication is incomplete",
            ));
        }
        let identity = (&ctx.tenant_id, &ctx.user_id, &ctx.consumer_id, tool, key);
        let id: Key = Sha256::digest(serde_json::to_vec(&identity).map_err(|_| HASH_ERROR)?).into();
        let args = arguments.digest().map_err(|_| HASH_ERROR)?;
        let tenant: Key = Sha256::digest(&ctx.tenant_id).into();
        let memory = match &self.0 {
            Backend::Unconfigured => return Err(NOT_CONFIGURED),
            Backend::Postgres(db) => return db.acquire(id, tenant, &args).await,
            Backend::Memory(memory) => memory,
        };
        let (mut rx, _slot) = {
            let mut inner = memory.inner.lock();
            let now = Instant::now();
            while let Some((_, key)) = inner.expiry.pop_front_if(|(end, _)| *end <= now) {
                inner.remove(&key);
            }
            if let Some(entry) = inner.entries.get(&id) {
                if entry.args != args {
                    return Err(CONFLICT);
                }
                let state = entry.state.borrow();
                if !matches!(*state, Outcome::InFlight) {
                    return state.clone().lookup();
                }
                (
                    entry.state.subscribe(),
                    Waiter::new(&memory.waiters, id, tenant)?,
                )
            } else {
                let usage = inner.tenants.get(&tenant);
                if inner.entries.len() >= MAX_ENTRIES
                    || usage.is_some_and(|u| u.count >= TENANT_ENTRIES)
                {
                    return Err(FULL);
                }
                inner.tenants.entry(tenant).or_default().count += 1;
                let state = watch::Sender::new(Outcome::InFlight);
                inner.entries.insert(
                    id,
                    Entry {
                        tenant,
                        args,
                        bytes: 0,
                        state,
                    },
                );
                return Ok(Lookup::New(Reservation::Memory(MemoryGuard {
                    store: memory,
                    id,
                    outcome: Outcome::Released,
                    bytes: 0,
                })));
            }
        };
        let wait = rx.wait_for(|state| !matches!(state, Outcome::InFlight));
        let state = match timeout(Duration::from_secs(120), wait).await {
            Ok(Ok(state)) => state.clone(),
            Ok(Err(_)) => Outcome::Uncertain,
            Err(_) => Outcome::InFlight,
        };
        state.lookup()
    }

    #[cfg(test)]
    pub(super) fn waiters(&self) -> usize {
        match &self.0 {
            Backend::Unconfigured => 0,
            Backend::Postgres(db) => db.waiters.lock().total,
            Backend::Memory(memory) => memory.waiters.lock().total,
        }
    }
}

impl Outcome {
    fn lookup<'a>(self) -> Result<Lookup<'a>, Refusal> {
        let (reason, message) = match self {
            Outcome::Completed(Some((status, body))) => return Ok(Lookup::Replay(status, body)),
            Outcome::Completed(None) => (
                "idempotency_result_not_kept",
                "Call completed but the result was not kept",
            ),
            Outcome::Uncertain => (
                "idempotency_outcome_unknown",
                "Outcome unknown, not re-executed. Please reconcile with the backend",
            ),
            Outcome::Released => (
                "idempotency_released",
                "First call ended without execution and may be retried",
            ),
            Outcome::InFlight => return Err(IN_PROGRESS),
        };
        Err((reason, StatusCode::CONFLICT, message))
    }
}

pub(super) enum Reservation<'a> {
    Memory(MemoryGuard<'a>),
    Postgres(postgres::Guard),
}

pub(super) struct MemoryGuard<'a> {
    store: &'a Memory,
    id: Key,
    outcome: Outcome,
    bytes: usize,
}

impl Reservation<'_> {
    pub(super) async fn dispatch(&mut self) -> Result<(), Refusal> {
        match self {
            Self::Memory(guard) => guard.outcome = Outcome::Uncertain,
            Self::Postgres(guard) => guard.dispatch().await?,
        }
        Ok(())
    }

    pub(super) async fn complete(self, status: StatusCode, body: &ToolsCallResponse) {
        // A fixed slice stops serialization as soon as the result exceeds the cap.
        let mut buffer = vec![0; MAX_RESULT];
        let mut output = std::io::Cursor::new(buffer.as_mut_slice());
        let size = serde_json::to_writer(&mut output, &(status.as_u16(), body))
            .ok()
            .map(|_| output.position() as usize);
        match self {
            Self::Memory(mut guard) => {
                guard.bytes = size.unwrap_or_default();
                guard.outcome = Outcome::Completed(size.map(|_| (status, Arc::new(body.clone()))));
            }
            Self::Postgres(guard) => guard.complete(size.map(|len| &buffer[..len])).await,
        }
    }
}

impl Drop for MemoryGuard<'_> {
    fn drop(&mut self) {
        let inner = &mut *self.store.inner.lock();
        let entry = inner
            .entries
            .get_mut(&self.id)
            .expect("in-flight reservation");
        if matches!(self.outcome, Outcome::Released) {
            entry.state.send_replace(Outcome::Released);
            inner.remove(&self.id);
            return;
        }
        let usage = inner
            .tenants
            .get_mut(&entry.tenant)
            .expect("reserved tenant");
        if usage.bytes + self.bytes > TENANT_BYTES {
            self.outcome = Outcome::Completed(None);
        } else {
            usage.bytes += self.bytes;
            entry.bytes = self.bytes;
        }
        inner
            .expiry
            .push_back((Instant::now() + self.store.retention, self.id));
        entry.state.send_replace(self.outcome.clone());
    }
}

#[cfg(test)]
mod tests {
    use super::super::handlers::ToolContent;
    use super::*;
    use crate::mcp::tools::dynamic_tool::tests::ctx_for_tenant;

    #[test]
    fn regression_idempotency_waiters_bounded_and_reclaimed() {
        let counts = Mutex::new(Waiters::default());
        let mut slots = Vec::new();
        for tenant in 0..TOTAL_WAITERS / TENANT_WAITERS {
            for i in 0..TENANT_WAITERS {
                let key = [(tenant * TENANT_WAITERS / MAX_WAITERS + i / MAX_WAITERS) as u8; 32];
                slots.push(Waiter::new(&counts, key, [tenant as u8; 32]).unwrap());
            }
            assert_eq!(
                Waiter::new(&counts, [254; 32], [tenant as u8; 32]).err(),
                Some(IN_PROGRESS)
            );
        }
        assert_eq!(
            Waiter::new(&counts, [255; 32], [255; 32]).err(),
            Some(IN_PROGRESS)
        );
        drop(slots);
        let counts = counts.lock();
        assert_eq!(counts.total, 0);
        assert!(counts.keys.is_empty() && counts.tenants.is_empty());
    }

    #[tokio::test(start_paused = true)]
    async fn regression_postgres_execution_deadline_precedes_retention() {
        let start = Instant::now();
        let result = bounded_postgres_execution(std::future::pending()).await;
        assert!(matches!(result, Err(ToolError::UpstreamUnavailable(_))));
        assert_eq!(start.elapsed(), Duration::from_secs(300));
    }

    async fn lookup<'a>(store: &'a Store, key: &str) -> Result<Lookup<'a>, Refusal> {
        let mut headers = HeaderMap::new();
        headers.insert(HEADER, key.parse().unwrap());
        let mut ctx = ctx_for_tenant("tenant");
        ctx.user_id = Some("user".into());
        store
            .acquire(&headers, &ctx, "test", &ToolArguments::default())
            .await
    }

    async fn reserve<'a>(store: &'a Store, key: &str) -> Reservation<'a> {
        let Lookup::New(guard) = lookup(store, key).await.unwrap() else {
            panic!("unexpected replay")
        };
        guard
    }

    #[tokio::test]
    async fn regression_incomplete_identity() {
        let store = Store::memory();
        let mut headers = HeaderMap::new();
        headers.insert(HEADER, "key".parse().unwrap());
        for (client, user) in [
            ("unknown", Some("user")),
            ("  ", Some("user")),
            ("client", None),
            ("client", Some(" ")),
        ] {
            let mut ctx = ctx_for_tenant("tenant");
            ctx.consumer_id = client.into();
            ctx.user_id = user.map(String::from);
            assert!(matches!(
                store
                    .acquire(&headers, &ctx, "test", &ToolArguments::default())
                    .await,
                Err((
                    "idempotency_identity_incomplete",
                    StatusCode::BAD_REQUEST,
                    "Identity required for deduplication is incomplete"
                ))
            ));
        }
    }

    #[tokio::test]
    async fn regression_waiter_limit_per_key() {
        use futures::FutureExt;
        let store = Store::memory();
        let _owner = reserve(&store, "a").await;
        let mut waiters: Vec<_> = (0..16).map(|_| Box::pin(lookup(&store, "a"))).collect();
        for waiter in &mut waiters {
            assert!(futures::poll!(waiter).is_pending());
        }
        let refusal = lookup(&store, "a").now_or_never().unwrap().err().unwrap();
        assert_eq!(refusal, IN_PROGRESS);
        waiters.pop();
        assert!(lookup(&store, "a").now_or_never().is_none());
    }

    #[tokio::test]
    async fn drop_wakes_waiters() {
        let store = Store::memory();
        for dispatched in [false, true] {
            let mut guard = reserve(&store, "a").await;
            let waiter = lookup(&store, "a");
            tokio::pin!(waiter);
            assert!(futures::poll!(&mut waiter).is_pending());
            if dispatched {
                guard.dispatch().await.unwrap();
            }
            drop(guard);
            let reason = if dispatched {
                "idempotency_outcome_unknown"
            } else {
                "idempotency_released"
            };
            assert_eq!(waiter.await.err().unwrap().0, reason);
        }
        assert!(matches!(
            lookup(&store, "a").await,
            Err(("idempotency_outcome_unknown", _, _))
        ));
    }

    #[tokio::test(start_paused = true)]
    async fn capacity_and_expiry() {
        let store = Store::memory();
        let mut guard = reserve(&store, "live").await;
        for i in 1..TENANT_ENTRIES {
            reserve(&store, &i.to_string())
                .await
                .dispatch()
                .await
                .unwrap();
        }
        assert_eq!(lookup(&store, "new").await.err().unwrap().1, 503);
        assert!(matches!(
            lookup(&store, "1").await,
            Err(("idempotency_outcome_unknown", _, _))
        ));
        let refusal = lookup(&store, "live").await.err().unwrap();
        assert_eq!(refusal.0, "idempotency_in_progress");
        let Backend::Memory(memory) = &store.0 else {
            unreachable!()
        };
        tokio::time::advance(memory.retention).await;
        drop(reserve(&store, "new").await);
        assert_eq!(memory.inner.lock().entries.len(), 1);
        guard.dispatch().await.unwrap();
        drop(guard);
        assert!(lookup(&store, "live").await.is_err());
    }

    #[tokio::test]
    async fn oversized_and_over_budget_results_keep_reservations() {
        let store = Store::memory();
        async fn save(mut guard: Reservation<'_>, size: usize) {
            let text = "x".repeat(size);
            let body = ToolsCallResponse {
                content: vec![ToolContent::Text { text }],
                is_error: None,
            };
            guard.dispatch().await.unwrap();
            guard.complete(StatusCode::OK, &body).await;
        }
        save(reserve(&store, "large").await, MAX_RESULT).await;
        for i in 0..TENANT_BYTES / MAX_RESULT {
            save(reserve(&store, &i.to_string()).await, MAX_RESULT - 128).await;
        }
        assert!(matches!(lookup(&store, "0").await, Ok(Lookup::Replay(..))));
        save(reserve(&store, "extra").await, MAX_RESULT - 128).await;
        for key in ["large", "extra"] {
            let refusal = lookup(&store, key).await.err().unwrap();
            assert_eq!(refusal.0, "idempotency_result_not_kept");
        }
    }
}
