use super::*;
use crate::{config::Config, state::AppState};
use tower::ServiceExt;

fn config(url: String, path: std::path::PathBuf) -> Config {
    Config {
        control_plane_url: Some(url),
        control_plane_api_key: Some(KEY.into()),
        subscription_snapshot_enabled: true,
        subscription_snapshot_gateway_id: Some(Uuid::from_u128(0xf1).to_string()),
        subscription_snapshot_path: Some(path),
        ..Default::default()
    }
}

#[test]
fn regression_cab3221_snapshot_config_bounds() {
    let mut c = config("https://example.test".into(), "/state/subs".into());
    assert!(!Config::default().subscription_snapshot_enabled);
    assert_eq!(
        (
            c.subscription_snapshot_interval_secs,
            c.subscription_snapshot_grace_secs
        ),
        (5, 900)
    );
    c.validate().unwrap();
    macro_rules! invalid {
        ($field:ident, $value:expr) => {{
            let mut bad = c.clone();
            bad.$field = $value;
            assert!(bad.validate().is_err(), stringify!($field = $value));
        }};
    }
    invalid!(control_plane_url, None);
    invalid!(control_plane_url, Some("  ".into()));
    invalid!(control_plane_url, Some("file:///bad".into()));
    invalid!(control_plane_url, Some("ftp://example.test".into()));
    invalid!(control_plane_api_key, None);
    invalid!(control_plane_api_key, Some(" ".into()));
    invalid!(control_plane_api_key, Some("bad\n".into()));
    invalid!(standalone, true);
    invalid!(subscription_snapshot_gateway_id, None);
    invalid!(subscription_snapshot_gateway_id, Some("wrong".into()));
    invalid!(
        subscription_snapshot_gateway_id,
        Some(Uuid::nil().to_string())
    );
    invalid!(subscription_snapshot_path, None);
    invalid!(subscription_snapshot_path, Some("relative".into()));
    invalid!(subscription_snapshot_path, Some("/dir/../subs".into()));
    invalid!(subscription_snapshot_path, Some("/".into()));
    invalid!(contract_state_path, Some("/state/./subs".into()));
    let contract = std::env::current_dir().unwrap().join("contracts.json");
    let mut alias = c.clone();
    alias.subscription_snapshot_path = Some(contract);
    alias.contract_state_path = Some("contracts.json".into());
    assert!(alias.validate().is_err());
    invalid!(subscription_snapshot_grace_secs, 0);
    invalid!(subscription_snapshot_grace_secs, 86401);
    invalid!(subscription_snapshot_interval_secs, 0);
    invalid!(subscription_snapshot_interval_secs, 900);
    invalid!(subscription_snapshot_interval_secs, 901);
    c.subscription_snapshot_grace_secs = 86400;
    c.validate().unwrap();
    c.subscription_snapshot_enabled = false;
    c.subscription_snapshot_interval_secs = 0;
    c.subscription_snapshot_path = None;
    c.validate().unwrap();
}

async fn scrape(state: &AppState) -> String {
    let response = crate::build_router(state.clone())
        .oneshot(
            axum::http::Request::get("/metrics")
                .body(axum::body::Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), 200);
    String::from_utf8(
        axum::body::to_bytes(response.into_body(), usize::MAX)
            .await
            .unwrap()
            .to_vec(),
    )
    .unwrap()
}
fn sample(metrics: &str, name: &str) -> i64 {
    let prefix = format!("stoa_subscription_snapshot_{name} ");
    metrics
        .lines()
        .find_map(|line| line.strip_prefix(&prefix))
        .unwrap_or_else(|| panic!("missing {name}"))
        .parse()
        .unwrap()
}

#[tokio::test]
async fn regression_cab3221_snapshot_restart_and_metrics() {
    let dir = tempfile::tempdir().unwrap();
    let server = MockServer::start().await;
    let c = config(server.uri(), dir.path().join("saved"));
    let state = AppState::new(c.clone());
    let before = scrape(&state).await;
    assert_eq!(sample(&before, "generation"), 0);
    assert_eq!(sample(&before, "age_seconds"), -1);
    for reason in ["missing", "expired"] {
        assert_eq!(
            sample(
                &before,
                &format!("unavailable_total{{reason=\"{reason}\"}}")
            ),
            0
        );
    }
    let mut value = vector();
    value["generated_at"] = json!(Utc::now() - chrono::Duration::seconds(120));
    answer(&server, body(sealed(value))).await;
    state.start_subscription_sync();
    state.clone().start_subscription_sync();
    let start = Instant::now();
    while !c.subscription_snapshot_path.as_ref().unwrap().exists() {
        assert!(start.elapsed() < Duration::from_secs(5));
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    let first = scrape(&state).await;
    assert_eq!(sample(&first, "generation"), 7);
    assert_eq!(server.received_requests().await.unwrap().len(), 1);
    drop(server);
    let restarted = AppState::new(c);
    restarted.restore_subscriptions();
    let after = scrape(&restarted).await;
    assert_eq!(sample(&after, "generation"), 7);
    assert!((120..130).contains(&sample(&first, "age_seconds")));
    assert!(sample(&after, "age_seconds") >= sample(&first, "age_seconds"));
    tokio::time::sleep(Duration::from_millis(1050)).await;
    assert!(sample(&scrape(&restarted).await, "age_seconds") > sample(&after, "age_seconds"));
}

#[tokio::test]
async fn regression_cab3221_shared_client_redirect_and_failed_save() {
    let dir = tempfile::tempdir().unwrap();
    let (server, target) = (MockServer::start().await, MockServer::start().await);
    let state = AppState::new(config(server.uri(), dir.path().join("absent/saved")));
    let sync = state.subscription_sync.as_ref().unwrap();
    assert!(sync.gateway_key.is_sensitive());
    answer(
        &server,
        ResponseTemplate::new(307).insert_header("location", target.uri()),
    )
    .await;
    assert_eq!(sync.pull().await, Err(SyncError::Status(307)));
    assert!(target.received_requests().await.unwrap().is_empty());
    assert_eq!(sample(&scrape(&state).await, "sync_failures_total"), 1);
    answer(&server, body(snapshot(3, false))).await;
    assert!(matches!(
        sync.pull().await,
        Err(SyncError::Snapshot(SnapshotError::NotSaved(_)))
    ));
    let metrics = scrape(&state).await;
    assert_eq!(sample(&metrics, "sync_failures_total"), 2);
    assert_eq!(sample(&metrics, "generation"), 3);
}

#[test]
#[allow(clippy::result_large_err)] // Figment Jail requires figment::Error.
fn regression_cab3221_snapshot_env() {
    figment::Jail::expect_with(|jail| {
        jail.clear_env();
        for (key, value) in [
            ("ENABLED", "true"),
            ("GATEWAY_ID", "00000000-0000-0000-0000-0000000000f1"),
            ("INTERVAL_SECS", "12"),
            ("GRACE_SECS", "123"),
            ("PATH", "/state/saved"),
        ] {
            jail.set_env(format!("STOA_SUBSCRIPTION_SNAPSHOT_{key}"), value);
        }
        let c = Config::load().unwrap();
        assert!(c.subscription_snapshot_enabled);
        assert_eq!(
            c.subscription_snapshot_gateway_id,
            Some(Uuid::from_u128(0xf1).to_string())
        );
        assert_eq!(
            (
                c.subscription_snapshot_interval_secs,
                c.subscription_snapshot_grace_secs
            ),
            (12, 123)
        );
        assert_eq!(c.subscription_snapshot_path, Some("/state/saved".into()));
        Ok(())
    });
}

fn capture_startup(run: impl FnOnce()) -> String {
    use crate::control_plane::tool_proxy::tests::LogBuffer;
    let logs = LogBuffer::default();
    let subscriber = tracing_subscriber::fmt()
        .with_writer(logs.clone())
        .with_ansi(false)
        .finish();
    tracing::subscriber::with_default(subscriber, run);
    let bytes = logs.0.lock().clone();
    String::from_utf8(bytes).unwrap()
}

#[test]
fn regression_cab3221_snapshot_rejects_url_credentials() {
    for userinfo in ["fixture", ":fixture", "fixture:fixture", "%66ixture"] {
        let c = config(
            format!("https://{userinfo}@cp.example.test"),
            "/state/subs".into(),
        );
        let err = c.validate().unwrap_err().to_string();
        assert!(!err.contains("fixture"));
        assert!(!err.contains("cp.example.test"));
    }
}

#[test]
fn regression_cab3221_snapshot_load_does_not_log_unvalidated_url() {
    figment::Jail::expect_with(|jail| {
        jail.clear_env();
        jail.set_env("STOA_CONTROL_PLANE_URL", "https://fixture@cp.example.test");
        jail.set_env("STOA_SUBSCRIPTION_SNAPSHOT_ENABLED", "true");
        let captured = capture_startup(|| {
            let c = Config::load().unwrap();
            assert!(c.subscription_snapshot_enabled);
            assert!(c.normalized_control_plane_url().is_some());
        });
        assert!(captured.contains("Configuration loaded"));
        assert!(!captured.contains("fixture"));
        assert!(!captured.contains("cp.example.test"));
        Ok(())
    });
}

#[tokio::test]
async fn regression_cab3221_snapshot_warns_only_for_remote_http() {
    for (url, enabled, warn) in [
        ("http://cp.example.test:8080/private", true, true),
        ("http://192.0.2.1:8080", true, true),
        ("http://[2001:db8::1]", true, true),
        ("http://localhost.example.test", true, true),
        ("https://cp.example.test", true, false),
        ("http://localhost:8080", true, false),
        ("http://127.0.0.2", true, false),
        ("http://[::1]:8080", true, false),
        ("http://cp.example.test", false, false),
    ] {
        let mut c = config(url.to_owned(), "/state/subs".into());
        c.subscription_snapshot_enabled = enabled;
        let captured = capture_startup(|| {
            c.validate().unwrap();
            let _state = AppState::new(c);
        });
        let warnings: Vec<_> = captured
            .lines()
            .filter(|l| l.contains("WARN") && l.contains("HTTPS"))
            .collect();
        assert_eq!(warnings.len(), usize::from(warn), "{url}");
        for line in warnings {
            assert!(
                !line.contains("://")
                    && !line.contains("example.test")
                    && !line.contains("private")
                    && !line.contains(KEY)
            );
        }
    }
}
