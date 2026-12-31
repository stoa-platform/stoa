// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

//! One in-memory store per gateway process. Entries are lost on restart and
//! are not shared between replicas.

use super::{handlers::ToolsCallResponse, tools::ToolContext};
use crate::audit::decision_journal::args_sha256;
use axum::http::{HeaderMap, StatusCode};
use parking_lot::Mutex;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::{HashMap, VecDeque};
use std::sync::Arc;
use tokio::{
    sync::watch,
    time::{timeout, Duration, Instant},
};

pub(super) const HEADER: &str = "idempotency-key";
const RETENTION: Duration = Duration::from_secs(24 * 3600);
const MAX_WAITERS: usize = 16;
const MAX_ENTRIES: usize = 100_000;
const TENANT_ENTRIES: usize = 10_000;
const TENANT_BYTES: usize = 8 * 1024 * 1024;
const MAX_RESULT: usize = 64 * 1024;

type Key = [u8; 32];
type Refusal = (&'static str, StatusCode, &'static str);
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

#[derive(Default)]
pub(crate) struct Store(Mutex<Inner>);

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
    pub(super) async fn acquire(
        &self,
        headers: &HeaderMap,
        ctx: &ToolContext,
        tool: &str,
        arguments: &Value,
    ) -> Result<Lookup<'_>, Refusal> {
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
        let args = args_sha256(arguments.clone()).map_err(|_| HASH_ERROR)?;
        let tenant: Key = Sha256::digest(&ctx.tenant_id).into();
        let mut rx = {
            let mut inner = self.0.lock();
            let now = Instant::now();
            while let Some((_, key)) = inner.expiry.pop_front_if(|(end, _)| *end <= now) {
                inner.remove(&key);
            }
            if let Some(entry) = inner.entries.get(&id) {
                if entry.args != args {
                    return Err((
                        "idempotency_key_conflict",
                        StatusCode::CONFLICT,
                        "Idempotency key already used with different arguments",
                    ));
                }
                if entry.state.receiver_count() >= MAX_WAITERS
                    && matches!(*entry.state.borrow(), Outcome::InFlight)
                {
                    return Err(IN_PROGRESS);
                }
                entry.state.subscribe()
            } else {
                let usage = inner.tenants.get(&tenant);
                if inner.entries.len() >= MAX_ENTRIES
                    || usage.is_some_and(|u| u.count >= TENANT_ENTRIES)
                {
                    return Err((
                        "idempotency_store_full",
                        StatusCode::SERVICE_UNAVAILABLE,
                        "Idempotency store full",
                    ));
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
                return Ok(Lookup::New(Reservation {
                    store: self,
                    id,
                    outcome: Outcome::Released,
                    bytes: 0,
                }));
            }
        };
        let wait = rx.wait_for(|state| !matches!(state, Outcome::InFlight));
        let state = match timeout(Duration::from_secs(120), wait).await {
            Ok(Ok(state)) => state.clone(),
            Ok(Err(_)) => Outcome::Uncertain,
            Err(_) => Outcome::InFlight,
        };
        let (reason, message) = match state {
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

    #[cfg(test)]
    pub(super) fn waiters(&self) -> usize {
        self.0
            .lock()
            .entries
            .values()
            .map(|e| e.state.receiver_count())
            .sum()
    }
}

pub(super) struct Reservation<'a> {
    store: &'a Store,
    id: Key,
    outcome: Outcome,
    bytes: usize,
}

impl Reservation<'_> {
    pub(super) fn dispatch(&mut self) {
        self.outcome = Outcome::Uncertain;
    }

    pub(super) fn complete(mut self, status: StatusCode, body: &ToolsCallResponse) {
        // A fixed slice stops serialization as soon as the result exceeds the cap.
        let mut buffer = vec![0; MAX_RESULT];
        let mut output = std::io::Cursor::new(buffer.as_mut_slice());
        let saved = serde_json::to_writer(&mut output, &(status.as_u16(), body))
            .ok()
            .map(|_| {
                self.bytes = output.position() as usize;
                (status, Arc::new(body.clone()))
            });
        self.outcome = Outcome::Completed(saved);
    }
}

impl Drop for Reservation<'_> {
    fn drop(&mut self) {
        let inner = &mut *self.store.0.lock();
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
            .push_back((Instant::now() + RETENTION, self.id));
        entry.state.send_replace(self.outcome.clone());
    }
}

#[cfg(test)]
mod tests {
    use super::super::handlers::ToolContent;
    use super::*;
    use crate::mcp::tools::dynamic_tool::tests::ctx_for_tenant;

    async fn lookup<'a>(store: &'a Store, key: &str) -> Result<Lookup<'a>, Refusal> {
        let mut headers = HeaderMap::new();
        headers.insert(HEADER, key.parse().unwrap());
        let mut ctx = ctx_for_tenant("tenant");
        ctx.user_id = Some("user".into());
        store.acquire(&headers, &ctx, "test", &Value::Null).await
    }

    async fn reserve<'a>(store: &'a Store, key: &str) -> Reservation<'a> {
        let Lookup::New(guard) = lookup(store, key).await.unwrap() else {
            panic!("unexpected replay")
        };
        guard
    }

    #[tokio::test]
    async fn regression_incomplete_identity() {
        let store = Store::default();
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
                store.acquire(&headers, &ctx, "test", &Value::Null).await,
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
        let store = Store::default();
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
        let store = Store::default();
        for dispatched in [false, true] {
            let mut guard = reserve(&store, "a").await;
            let waiter = lookup(&store, "a");
            tokio::pin!(waiter);
            assert!(futures::poll!(&mut waiter).is_pending());
            if dispatched {
                guard.dispatch();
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
        let store = Store::default();
        let mut guard = reserve(&store, "live").await;
        for i in 1..TENANT_ENTRIES {
            reserve(&store, &i.to_string()).await.dispatch();
        }
        assert_eq!(lookup(&store, "new").await.err().unwrap().1, 503);
        assert!(matches!(
            lookup(&store, "1").await,
            Err(("idempotency_outcome_unknown", _, _))
        ));
        let refusal = lookup(&store, "live").await.err().unwrap();
        assert_eq!(refusal.0, "idempotency_in_progress");
        tokio::time::advance(RETENTION).await;
        drop(reserve(&store, "new").await);
        assert_eq!(store.0.lock().entries.len(), 1);
        guard.dispatch();
        drop(guard);
        assert!(lookup(&store, "live").await.is_err());
    }

    #[tokio::test]
    async fn oversized_and_over_budget_results_keep_reservations() {
        let store = Store::default();
        let save = |mut guard: Reservation<'_>, size| {
            let text = "x".repeat(size);
            let body = ToolsCallResponse {
                content: vec![ToolContent::Text { text }],
                is_error: None,
            };
            guard.dispatch();
            guard.complete(StatusCode::OK, &body);
        };
        save(reserve(&store, "large").await, MAX_RESULT);
        for i in 0..TENANT_BYTES / MAX_RESULT {
            save(reserve(&store, &i.to_string()).await, MAX_RESULT - 128);
        }
        assert!(matches!(lookup(&store, "0").await, Ok(Lookup::Replay(..))));
        save(reserve(&store, "extra").await, MAX_RESULT - 128);
        for key in ["large", "extra"] {
            let refusal = lookup(&store, key).await.err().unwrap();
            assert_eq!(refusal.0, "idempotency_result_not_kept");
        }
    }
}
