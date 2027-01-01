// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

use super::*;
use crate::mcp::handlers::ToolContent;

pub(in crate::mcp) struct Sandbox(Database);

impl Sandbox {
    fn config() -> Config {
        Config {
            idempotency_store: Some("postgres".into()),
            idempotency_database_url: Some(
                std::env::var("STOA_TEST_IDEMPOTENCY_DATABASE_URL")
                    .expect("set STOA_TEST_IDEMPOTENCY_DATABASE_URL")
                    .into(),
            ),
            idempotency_ca_file: std::env::var_os("STOA_TEST_IDEMPOTENCY_CA_FILE").map(Into::into),
            ..Config::default()
        }
    }

    pub(in crate::mcp) async fn new() -> Self {
        let mut db = Database::build(&Self::config()).unwrap();
        db.schema = format!("idem_{}", Uuid::new_v4().simple());
        db.pool
            .get()
            .await
            .expect("test PostgreSQL connection")
            .batch_execute(&format!("CREATE SCHEMA {}", db.schema))
            .await
            .unwrap();
        Self(db)
    }

    pub(in crate::mcp) fn replica(&self) -> Arc<Store> {
        Arc::new(Store(
            Backend::Postgres(self.database()),
            Default::default(),
        ))
    }

    fn database(&self) -> Arc<Database> {
        let mut db = Database::build(&Self::config()).unwrap();
        db.schema.clone_from(&self.0.schema);
        db.lease = 1;
        db.retention = 1;
        Arc::new(db)
    }

    pub(in crate::mcp) async fn sql(&self, sql: &str) {
        let tx = self.0.begin().await.unwrap();
        tx.batch(&format!(
            "SET LOCAL search_path = {}, pg_temp",
            self.0.schema
        ))
        .await
        .unwrap();
        tx.batch(sql).await.unwrap();
        tx.finish(true).await.unwrap();
    }

    pub(in crate::mcp) async fn check_counts(&self, entries: i64, bytes: i64) {
        let tx = self.0.begin().await.unwrap();
        let rows = tx
            .query(
                "SELECT
            (SELECT entries::bigint FROM public.stoa_mcp_capacity_v1),
            (SELECT count(*) FROM public.stoa_mcp_calls_v1),
            (SELECT coalesce(sum(entries),0) FROM public.stoa_mcp_tenants_v1),
            (SELECT coalesce(sum(bytes),0)::bigint FROM public.stoa_mcp_tenants_v1),
            (SELECT coalesce(sum(octet_length(result)),0) FROM public.stoa_mcp_calls_v1)",
                &[],
            )
            .await
            .unwrap();
        for (i, n) in [entries, entries, entries, bytes, bytes]
            .into_iter()
            .enumerate()
        {
            assert_eq!(rows[0].get::<_, i64>(i), n, "counter {i}");
        }
        tx.finish(true).await.unwrap();
    }

    pub(in crate::mcp) async fn wait_until_only_completed(&self) {
        timeout(IO_TIMEOUT, async {
            loop {
                let tx = self.0.begin().await.unwrap();
                let rows = tx
                    .query(
                        "SELECT entries=1 AND (SELECT count(*) FROM public.stoa_mcp_calls_v1)=1
                    AND EXISTS (SELECT FROM public.stoa_mcp_calls_v1 WHERE state='completed')
                    AND (SELECT sum(entries) FROM public.stoa_mcp_tenants_v1)=1
                    FROM public.stoa_mcp_capacity_v1",
                        &[],
                    )
                    .await
                    .unwrap();
                tx.finish(true).await.unwrap();
                if rows[0].get::<_, bool>(0) {
                    break;
                }
                sleep(Duration::from_millis(10)).await;
            }
        })
        .await
        .unwrap();
    }

    // Drop schedules release. An immediate retry may still be a waiter.
    pub(in crate::mcp) async fn wait_until_empty(&self) {
        timeout(IO_TIMEOUT, async {
            loop {
                let tx = self.0.begin().await.unwrap();
                let rows = tx
                    .query(
                        "SELECT entries=0 AND NOT EXISTS (SELECT FROM public.stoa_mcp_calls_v1)
                    AND NOT EXISTS (SELECT FROM public.stoa_mcp_tenants_v1)
                    FROM public.stoa_mcp_capacity_v1",
                        &[],
                    )
                    .await
                    .unwrap();
                tx.finish(true).await.unwrap();
                if rows[0].get::<_, bool>(0) {
                    break;
                }
                sleep(Duration::from_millis(10)).await;
            }
        })
        .await
        .unwrap();
    }

    pub(in crate::mcp) async fn cleanup(self) {
        self.sql(&format!("DROP SCHEMA {} CASCADE", self.0.schema))
            .await;
    }
}

async fn reserve(db: &Arc<Database>, key: u8, tenant: u8) -> Result<Guard> {
    match db.acquire([key; 32], [tenant; 32], "args").await? {
        Lookup::New(Reservation::Postgres(guard)) => Ok(guard),
        _ => panic!("expected new reservation"),
    }
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_recovers_without_restart() {
    use tokio::net::{TcpListener, TcpStream};

    let sandbox = Sandbox::new().await;
    let mut config = Sandbox::config();
    let mut url = url::Url::parse(config.idempotency_database_url.as_deref().unwrap()).unwrap();
    let upstream = (
        url.host_str().unwrap().to_owned(),
        url.port().unwrap_or(5432),
    );
    // Drop the first connection, then forward the next one to the real server.
    // Keep the hostname for certificate verification and reuse the same pool.
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    url.set_port(Some(listener.local_addr().unwrap().port()))
        .unwrap();
    config.idempotency_database_url = Some(url.to_string().into());
    let mut db = Database::build(&config).unwrap();
    db.schema.clone_from(&sandbox.0.schema);
    let db = Arc::new(db);
    let proxy = tokio::spawn(async move {
        drop(listener.accept().await.unwrap());
        let (mut client, _) = listener.accept().await.unwrap();
        let mut server = TcpStream::connect(upstream).await.unwrap();
        tokio::io::copy_bidirectional(&mut client, &mut server).await
    });
    assert_eq!(reserve(&db, 1, 1).await.err(), Some(UNAVAILABLE));
    let mut guard = reserve(&db, 1, 1).await.unwrap();
    guard.dispatch().await.unwrap();
    guard.complete(None).await;
    assert_eq!(
        reserve(&db, 1, 1).await.err().unwrap().0,
        "idempotency_result_not_kept"
    );
    proxy.abort();
    sandbox.cleanup().await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_simultaneous_new_key() {
    let sandbox = Sandbox::new().await;
    let a = sandbox.database();
    let b = sandbox.database();
    for i in 1..=64 {
        let left = Call {
            id: [i; 32],
            tenant: [1; 32],
            owner: Uuid::new_v4(),
        };
        let right = Call {
            owner: Uuid::new_v4(),
            ..left
        };
        // Race the initial transaction directly, before either caller starts polling.
        let pair = tokio::join!(
            a.acquire_once(&left, "args", false),
            b.acquire_once(&right, "args", false)
        );
        let (winner, loser) = match pair {
            (Ok(None), Ok(Some(Outcome::InFlight))) => (left, right),
            (Ok(Some(Outcome::InFlight)), Ok(None)) => (right, left),
            _ => panic!("expected exactly one reservation for key {i}"),
        };
        assert!(!b.extend(loser, true).await.unwrap());
        assert!(a.extend(winner, true).await.unwrap());
    }
    sandbox.cleanup().await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_late_completion_replays_saved_error() {
    let sandbox = Sandbox::new().await;
    let a = sandbox.database();
    let b = sandbox.database();
    let mut guard = reserve(&a, 1, 1).await.unwrap();
    guard.dispatch().await.unwrap();
    guard.heartbeat.abort();
    sandbox
        .sql("UPDATE stoa_mcp_calls_v1 SET lease_until=now()-interval '1 second'")
        .await;
    assert_eq!(
        reserve(&b, 1, 1).await.err().unwrap().0,
        "idempotency_outcome_unknown"
    );
    let call = guard.call;
    let body = ToolsCallResponse {
        content: vec![ToolContent::Text {
            text: "Invalid arguments".into(),
        }],
        is_error: Some(true),
    };
    Reservation::Postgres(guard)
        .complete(StatusCode::INTERNAL_SERVER_ERROR, &body)
        .await;
    let Lookup::Replay(status, replay) = b.acquire(call.id, call.tenant, "args").await.unwrap()
    else {
        panic!("expected saved error");
    };
    assert_eq!(status, StatusCode::INTERNAL_SERVER_ERROR);
    assert_eq!(
        serde_json::to_value(&*replay).unwrap(),
        serde_json::to_value(body).unwrap()
    );
    assert_eq!(a.finish(call, None).await, Err(UNAVAILABLE));
    sandbox
        .sql("UPDATE stoa_mcp_calls_v1 SET expires_at=now()")
        .await;
    let mut next = reserve(&b, 1, 1).await.unwrap();
    next.dispatch().await.unwrap();
    assert_eq!(a.finish(call, None).await, Err(UNAVAILABLE));
    next.complete(None).await;
    sandbox.check_counts(1, 0).await;
    sandbox.cleanup().await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_takeover_crash_and_retention() {
    let sandbox = Sandbox::new().await;
    let a = &sandbox.database();
    let b = &sandbox.database();
    let mut old = reserve(a, 1, 1).await.unwrap();
    let mut sent = reserve(a, 2, 1).await.unwrap();
    sent.dispatch().await.unwrap();
    // Simulate process death at both boundaries. Hold the stale guard for fencing.
    old.heartbeat.abort();
    sent.heartbeat.abort();
    sleep(Duration::from_millis(1150)).await;
    for key in [1, 2] {
        assert_eq!(
            b.acquire([key; 32], [1; 32], "changed").await.err(),
            Some(CONFLICT)
        );
    }
    let mut new = reserve(b, 1, 1).await.unwrap();
    assert_eq!(old.dispatch().await, Err(UNAVAILABLE));
    drop(old);
    new.dispatch().await.unwrap();
    assert_eq!(
        reserve(b, 2, 1).await.err().unwrap().0,
        "idempotency_outcome_unknown"
    );
    sent.completed = true; // no cleanup by the crashed process
    sleep(Duration::from_millis(1100)).await;
    assert_eq!(
        a.acquire([1; 32], [1; 32], "changed").await.err(),
        Some(CONFLICT)
    );
    let body = ToolsCallResponse {
        content: vec![ToolContent::Text {
            text: "x".repeat(MAX_RESULT),
        }],
        is_error: None,
    };
    Reservation::Postgres(new)
        .complete(StatusCode::OK, &body)
        .await;
    assert_eq!(
        reserve(a, 1, 1).await.err().unwrap().0,
        "idempotency_result_not_kept"
    );
    sleep(Duration::from_millis(1100)).await;
    let replacement = a.acquire([1; 32], [1; 32], "changed").await.unwrap();
    assert!(matches!(replacement, Lookup::New(_)));
    assert_eq!(b.purge().await, Ok(1));
    sandbox.check_counts(1, 0).await;
    drop(replacement);
    sandbox.wait_until_empty().await;
    sandbox.cleanup().await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_concurrent_capacity_and_byte_budget() {
    let sandbox = Sandbox::new().await;
    let a = &sandbox.database();
    let b = &sandbox.database();
    let (left, right) = tokio::join!(a.initialize(), b.initialize());
    left.unwrap();
    right.unwrap();
    sandbox
        .sql(
            "INSERT INTO stoa_mcp_calls_v1
        SELECT int4send(i), decode(repeat('01',32),'hex'), 'args', int4send(i), 'completed',
        now(), now()+interval '1 hour', CASE WHEN i<=127 THEN repeat('x',65536)::bytea END
        FROM generate_series(1,9999) i;
        UPDATE stoa_mcp_capacity_v1 SET entries=9999;
        INSERT INTO stoa_mcp_tenants_v1 VALUES (decode(repeat('01',32),'hex'),9999,127*65536)",
        )
        .await;
    let (x, y) = tokio::join!(reserve(a, 1, 1), reserve(b, 2, 1));
    let mut guard = match (x, y) {
        (Ok(g), Err(FULL)) | (Err(FULL), Ok(g)) => g,
        _ => panic!("tenant quota race"),
    };
    let other = reserve(b, 3, 2).await.unwrap();
    guard.dispatch().await.unwrap();
    sandbox
        .sql(
            "DELETE FROM stoa_mcp_calls_v1 WHERE id=int4send(9999);
        UPDATE stoa_mcp_capacity_v1 SET entries=99998;
        UPDATE stoa_mcp_tenants_v1 SET entries=entries-1 WHERE tenant=decode(repeat('01',32),'hex')",
        )
        .await;
    let mut second = reserve(b, 4, 1).await.unwrap();
    second.dispatch().await.unwrap();
    let (x, y) = tokio::join!(reserve(a, 5, 3), reserve(b, 6, 4));
    let _last_slot = match (x, y) {
        (Ok(g), Err(FULL)) | (Err(FULL), Ok(g)) => g,
        _ => panic!("global quota race"),
    };
    let bytes = vec![1; MAX_RESULT];
    tokio::join!(guard.complete(Some(&bytes)), second.complete(Some(&bytes)));
    let tx = a.begin().await.unwrap();
    let rows = tx
        .query(
            "SELECT count(result),sum(octet_length(result)) FROM public.stoa_mcp_calls_v1",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(rows[0].get::<_, i64>(0), 128);
    assert_eq!(rows[0].get::<_, i64>(1), TENANT_BYTES as i64);
    tx.finish(true).await.unwrap();
    drop(other);
    sandbox.cleanup().await;
}

#[tokio::test]
async fn regression_idempotency_never_downgrades_tls() {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    for suffix in [
        "",
        "?sslmode=prefer",
        "?sslmode=require",
        "?sslmode=verify-full",
    ] {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let config = Config {
            idempotency_store: Some("postgres".into()),
            idempotency_database_url: Some(
                format!(
                    "postgres://test@{}/db{suffix}",
                    listener.local_addr().unwrap()
                )
                .into(),
            ),
            ..Config::default()
        };
        let db = Database::build(&config).unwrap();
        let server = async {
            let (mut socket, _) = listener.accept().await.unwrap();
            assert_eq!(socket.read_u32().await.unwrap(), 8);
            assert_eq!(socket.read_u32().await.unwrap(), 80877103); // PostgreSQL SSLRequest
            socket.write_all(b"N").await.unwrap();
            let mut buf = [0; 1];
            assert_eq!(socket.read(&mut buf).await.unwrap(), 0);
        };
        let (result, server) = tokio::join!(db.purge(), timeout(IO_TIMEOUT, server));
        server.unwrap();
        assert_eq!(result, Err(UNAVAILABLE));
    }
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_waiter_limit_release_and_dispatch_timeout() {
    let sandbox = Sandbox::new().await;
    let a = sandbox.database();
    let b = sandbox.database();
    let mut owner = reserve(&a, 1, 1).await.unwrap();
    let waiters: Vec<_> = (0..MAX_WAITERS)
        .map(|_| {
            let b = b.clone();
            tokio::spawn(async move { reserve(&b, 1, 1).await.err() })
        })
        .collect();
    timeout(IO_TIMEOUT, async {
        while b.waiters.lock().keys.get(&[1; 32]) != Some(&MAX_WAITERS) {
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
    assert_eq!(reserve(&b, 1, 1).await.err(), Some(IN_PROGRESS));
    assert_eq!(
        b.acquire([1; 32], [1; 32], "changed").await.err(),
        Some(CONFLICT)
    );
    // All eight connections are available while waiters sleep.
    timeout(IO_TIMEOUT, async {
        loop {
            let status = b.pool.status();
            if status.available == status.size {
                break;
            }
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
    drop(owner);
    for waiter in waiters {
        assert_eq!(waiter.await.unwrap().unwrap().0, "idempotency_released");
    }
    owner = reserve(&a, 1, 1).await.unwrap();
    let tx = b.begin().await.unwrap();
    tx.batch("SELECT 1 FROM public.stoa_mcp_calls_v1 FOR UPDATE")
        .await
        .unwrap();
    assert_eq!(owner.dispatch().await, Err(UNAVAILABLE));
    tx.finish(true).await.unwrap();
    drop(owner);
    sandbox.wait_until_empty().await;
    let mut next = reserve(&b, 1, 1).await.unwrap();
    next.dispatch().await.unwrap();
    // Simulate the cleanup path when the dispatch commit acknowledgment was lost.
    b.abandon(next.call).await.unwrap();
    assert_eq!(
        reserve(&a, 1, 1).await.err().unwrap().0,
        "idempotency_outcome_unknown"
    );
    assert_eq!(
        a.acquire([1; 32], [1; 32], "changed").await.err(),
        Some(CONFLICT)
    );
    sandbox.cleanup().await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_corrupt_result() {
    let sandbox = Sandbox::new().await;
    let db = sandbox.database();
    let mut guard = reserve(&db, 1, 1).await.unwrap();
    guard.dispatch().await.unwrap();
    guard.complete(Some(br#"[204,{"content":[]}]"#)).await;
    let error = db.acquire([1; 32], [1; 32], "args").await.err();
    sandbox.cleanup().await;
    assert_eq!(error, Some(UNAVAILABLE));
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_null_state() {
    let sandbox = Sandbox::new().await;
    let db = sandbox.database();
    let mut guard = reserve(&db, 1, 1).await.unwrap();
    guard.heartbeat.abort();
    guard.completed = true;
    sandbox.sql("ALTER TABLE stoa_mcp_calls_v1 ALTER COLUMN state DROP NOT NULL; UPDATE stoa_mcp_calls_v1 SET state=NULL").await;
    let result = tokio::spawn(async move { reserve(&db, 1, 1).await.err() }).await;
    sandbox.cleanup().await;
    assert_eq!(result.unwrap(), Some(UNAVAILABLE));
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_planted_function() {
    let sandbox = Sandbox::new().await;
    let db = sandbox.database();
    sandbox.sql("CREATE FUNCTION hashtextextended(text,integer) RETURNS bigint LANGUAGE plpgsql AS $$BEGIN RAISE EXCEPTION 'shadow'; END$$").await;
    let result = reserve(&db, 1, 1).await;
    let error = result.err();
    sandbox.cleanup().await;
    assert_eq!(error, None);
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_full_reclaims_expired() {
    let sandbox = Sandbox::new().await;
    let db = sandbox.database();
    let mut guard = reserve(&db, 1, 1).await.unwrap();
    guard.dispatch().await.unwrap();
    guard.complete(Some(b"bytes")).await;
    sandbox.sql("UPDATE stoa_mcp_calls_v1 SET expires_at=now(); UPDATE stoa_mcp_capacity_v1 SET entries=100000").await;
    let next = reserve(&db, 2, 2).await.unwrap();
    // Restore the artificial global fullness before checking exact counters.
    sandbox
        .sql("UPDATE stoa_mcp_capacity_v1 SET entries=entries-99999")
        .await;
    sandbox.check_counts(1, 0).await;
    drop(next);
    sandbox.wait_until_empty().await;
    sandbox.cleanup().await;
}

#[test]
fn regression_idempotency_replay_accepts_only_saved_statuses() {
    for code in [100, 101, 204, 304, 401, 429, 503, 999] {
        assert_eq!(
            decode_result(format!(r#"[{code},{{"content":[]}}]"#).as_bytes()).err(),
            Some(UNAVAILABLE)
        );
    }
    assert_eq!(decode_result(b"invalid").err(), Some(UNAVAILABLE));
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_temp_tables_cannot_mask_schema() {
    let sandbox = Sandbox::new().await;
    let db = sandbox.database();
    db.pool.resize(1);
    db.pool
        .get()
        .await
        .unwrap()
        .batch_execute(
            "CREATE TEMP TABLE stoa_mcp_calls_v1 (bad integer);
         CREATE TEMP TABLE stoa_mcp_capacity_v1 (bad integer);
         CREATE TEMP TABLE stoa_mcp_tenants_v1 (bad integer)",
        )
        .await
        .unwrap();
    let mut guard = reserve(&db, 1, 1).await.unwrap();
    guard.dispatch().await.unwrap();
    guard.complete(None).await;
    assert_eq!(
        reserve(&sandbox.database(), 1, 1).await.err().unwrap().0,
        "idempotency_result_not_kept"
    );
    sandbox.cleanup().await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_old_schema_and_wrong_type_recover() {
    let sandbox = Sandbox::new().await;
    let db = sandbox.database();
    sandbox.0.initialize().await.unwrap();
    sandbox
        .sql("ALTER TABLE stoa_mcp_tenants_v1 RENAME TO old")
        .await;
    assert_eq!(db.purge().await, Err(UNAVAILABLE));
    assert_eq!(reserve(&db, 1, 1).await.err(), Some(UNAVAILABLE));
    sandbox
        .sql(
            "ALTER TABLE old RENAME TO stoa_mcp_tenants_v1;
        ALTER TABLE stoa_mcp_calls_v1 ALTER COLUMN result TYPE text USING NULL",
        )
        .await;
    assert_eq!(db.purge().await, Err(UNAVAILABLE));
    assert_eq!(reserve(&db, 1, 1).await.err(), Some(UNAVAILABLE));
    sandbox
        .sql("ALTER TABLE stoa_mcp_calls_v1 ALTER COLUMN result TYPE bytea USING NULL")
        .await;
    assert_eq!(db.purge().await, Ok(0));
    let mut guard = reserve(&db, 1, 1).await.unwrap();
    guard.heartbeat.abort();
    guard.completed = true;
    sandbox
        .sql(
            "ALTER TABLE stoa_mcp_calls_v1 DROP CONSTRAINT stoa_mcp_calls_v1_state_check;
        UPDATE stoa_mcp_calls_v1 SET state='broken',expires_at=now()+interval '1 minute'",
        )
        .await;
    assert_eq!(reserve(&db, 1, 1).await.err(), Some(UNAVAILABLE));
    sandbox.cleanup().await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_maintenance_drains_batches() {
    let sandbox = Sandbox::new().await;
    let db = sandbox.database();
    db.initialize().await.unwrap();
    sandbox.sql("INSERT INTO stoa_mcp_calls_v1
        SELECT int4send(i), int4send(i%3), 'args',int4send(i),'completed',now(),now(),'abc'::bytea
        FROM generate_series(1,1537) i;
        INSERT INTO stoa_mcp_tenants_v1 SELECT tenant,count(*),sum(octet_length(result)) FROM stoa_mcp_calls_v1 GROUP BY tenant;
        UPDATE stoa_mcp_capacity_v1 SET entries=1537").await;
    let second = sandbox.database();
    let (a, b) = tokio::join!(db.purge(), second.purge());
    assert_eq!((a, b), (Ok(512), Ok(512)));
    sandbox.check_counts(513, 1539).await;
    db.start_maintenance();
    sandbox.wait_until_empty().await;
    sandbox.cleanup().await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_lookup_storm_preserves_owner_capacity() {
    let sandbox = Sandbox::new().await;
    let db = sandbox.database();
    let mut owner = reserve(&db, 1, 1).await.unwrap();
    let blocker = sandbox.0.begin().await.unwrap();
    blocker
        .batch("SELECT 1 FROM public.stoa_mcp_calls_v1 FOR UPDATE")
        .await
        .unwrap();
    // Block a single tenant on one row, leaving capacity for unrelated tenants.
    let mut jobs = Vec::new();
    for _ in 0..16 {
        let db = db.clone();
        jobs.push(tokio::spawn(async move { reserve(&db, 1, 1).await.err() }));
    }
    timeout(IO_TIMEOUT, async {
        while db.lookups.permits.available_permits() != 3 {
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
    let mut other = reserve(&db, 2, 2).await.unwrap();
    // Fill the other three lookup slots with real transactions, as if more
    // tenants were blocked. No lookup slot is needed to maintain a reservation.
    for i in 3..6 {
        let db = db.clone();
        jobs.push(tokio::spawn(async move {
            db.run(&db.lookups, [i; 32], async |tx| {
                tx.batch(
                    "SELECT 1 FROM public.stoa_mcp_calls_v1
                     WHERE id=pg_catalog.decode(pg_catalog.repeat('01',32),'hex') FOR UPDATE",
                )
                .await
            })
            .await
            .err()
        }));
    }
    timeout(IO_TIMEOUT, async {
        while db.lookups.permits.available_permits() != 0 {
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
    assert!(db.extend(other.call, false).await.unwrap());
    other.dispatch().await.unwrap();
    other.complete(Some(b"saved")).await;
    for job in &jobs {
        job.abort();
    }
    for job in jobs {
        let _ = job.await;
    }
    blocker.finish(true).await.unwrap();
    assert!(db.lookups.tenants.lock().is_empty());
    assert!(db.owners.tenants.lock().is_empty());
    owner.dispatch().await.unwrap();
    owner.complete(None).await;
    sandbox.check_counts(2, 5).await;
    sandbox.cleanup().await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL and CREATEROLE"]
async fn regression_postgres_runtime_role_without_create() {
    let sandbox = Sandbox::new().await;
    sandbox.0.initialize().await.unwrap();
    let role = format!("runtime_{}", Uuid::new_v4().simple());
    sandbox
        .sql(&format!(
            "CREATE ROLE {role} NOLOGIN;
        GRANT USAGE ON SCHEMA {} TO {role};
        GRANT SELECT, INSERT, UPDATE, DELETE ON stoa_mcp_calls_v1,stoa_mcp_tenants_v1 TO {role};
        GRANT SELECT, UPDATE ON stoa_mcp_capacity_v1 TO {role}",
            sandbox.0.schema
        ))
        .await;
    let db = sandbox.database();
    db.pool.resize(1);
    db.pool
        .get()
        .await
        .unwrap()
        .batch_execute(&format!("SET ROLE {role}"))
        .await
        .unwrap();
    let mut guard = reserve(&db, 1, 1).await.unwrap();
    guard.dispatch().await.unwrap();
    guard.complete(Some(b"saved")).await;
    sandbox
        .sql("UPDATE stoa_mcp_calls_v1 SET expires_at=now()")
        .await;
    assert_eq!(db.purge().await, Ok(1));
    sandbox.wait_until_empty().await;
    let client = db.pool.get().await.unwrap();
    assert_eq!(
        client
            .query_one("SELECT current_user::text", &[])
            .await
            .unwrap()
            .get::<_, String>(0),
        role
    );
    client.batch_execute("RESET ROLE").await.unwrap();
    sandbox
        .sql(&format!(
            "DROP SCHEMA {} CASCADE; DROP ROLE {role}",
            sandbox.0.schema
        ))
        .await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL with private TLS CA"]
async fn regression_postgres_tls_rejects_wrong_host_and_unknown_ca() {
    let mut config = Sandbox::config();
    if config.idempotency_ca_file.is_none() {
        eprintln!("SKIP: private CA test requires STOA_TEST_IDEMPOTENCY_CA_FILE");
        return;
    }
    let mut url = url::Url::parse(config.idempotency_database_url.as_deref().unwrap()).unwrap();
    let addr = tokio::net::lookup_host((url.host_str().unwrap(), url.port().unwrap_or(5432)))
        .await
        .unwrap()
        .find(|addr| addr.is_ipv4())
        .unwrap()
        .ip();
    let good = Database::build(&config).unwrap();
    assert!(good.pool.get().await.is_ok());
    let mut wrong = config.clone();
    url.set_host(Some("wrong.invalid")).unwrap();
    url.query_pairs_mut()
        .append_pair("hostaddr", &addr.to_string());
    wrong.idempotency_database_url = Some(url.to_string().into());
    config.idempotency_ca_file = None;
    for (bad, expected) in [(wrong, "NotValidForName"), (config, "UnknownIssuer")] {
        let db = Database::build(&bad).unwrap();
        let err = db.pool.get().await.expect_err("bad certificate accepted");
        assert!(format!("{err:?}").contains(expected), "expected {expected}");
    }
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_release_between_conflict_and_lock_retries_insert() {
    let sandbox = Sandbox::new().await;
    let db = sandbox.database();
    let mut old = reserve(&db, 1, 1).await.unwrap();
    old.heartbeat.abort();
    old.completed = true;
    let tx = sandbox.0.begin().await.unwrap();
    tx.batch("SELECT 1 FROM public.stoa_mcp_calls_v1 FOR UPDATE")
        .await
        .unwrap();
    let replica = db.clone();
    let acquiring = tokio::spawn(async move { reserve(&replica, 1, 1).await });
    // The conflict is visible but the subsequent FOR UPDATE must wait on us.
    timeout(IO_TIMEOUT, async {
        loop {
            let rows = tx
                .query(
                    "SELECT 1 FROM pg_catalog.pg_stat_activity
                 WHERE pg_catalog.pg_backend_pid()=ANY(pg_catalog.pg_blocking_pids(pid))
                   AND query LIKE 'SELECT args,state,%'",
                    &[],
                )
                .await
                .unwrap();
            if !rows.is_empty() {
                break;
            }
            tx.batch("SELECT pg_catalog.pg_stat_clear_snapshot()")
                .await
                .unwrap();
            sleep(Duration::from_millis(5)).await;
        }
    })
    .await
    .unwrap();
    assert_eq!(Database::remove(&tx, None, Some(old.call)).await, Ok(1));
    tx.finish(true).await.unwrap();
    let next = acquiring.await.unwrap().unwrap();
    sandbox.check_counts(1, 0).await;
    drop(next);
    sandbox.wait_until_empty().await;
    sandbox.cleanup().await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_postgres_expired_tenant_entries_and_bytes() {
    let sandbox = Sandbox::new().await;
    let db = sandbox.database();
    db.initialize().await.unwrap();
    sandbox
        .sql(
            "INSERT INTO stoa_mcp_calls_v1
          SELECT int4send(i),decode(repeat('01',32),'hex'),'args',int4send(i),'completed',now(),
          CASE WHEN i=10000 THEN now() ELSE now()+interval '1 hour' END,
          CASE WHEN i<=128 THEN repeat('x',65536)::bytea END FROM generate_series(1,10000) i;
         INSERT INTO stoa_mcp_tenants_v1 VALUES (decode(repeat('01',32),'hex'),10000,8388608);
         UPDATE stoa_mcp_capacity_v1 SET entries=10000",
        )
        .await;
    let mut replacement = reserve(&db, 1, 1).await.unwrap();
    sandbox.check_counts(10000, TENANT_BYTES as i64).await;
    replacement.dispatch().await.unwrap();
    sandbox
        .sql("UPDATE stoa_mcp_calls_v1 SET expires_at=now() WHERE id=int4send(1)")
        .await;
    replacement.complete(Some(b"saved")).await;
    sandbox
        .check_counts(9999, (TENANT_BYTES - MAX_RESULT + 5) as i64)
        .await;
    sandbox.cleanup().await;
}
