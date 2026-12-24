// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

//! Durable queue between tool decisions and the Control Plane audit log.

use std::{io, sync::Arc, time::Duration};

use reqwest::Client;

use super::{emitter::declare_gap, AuditEmitter, AuditEvent, AuditSpool, SpoolConfig};
use crate::{config::Config, metrics};

const IDLE_DELAY: Duration = Duration::from_secs(1);
const MAX_DELAY: Duration = Duration::from_secs(60);

pub struct AuditForwarder {
    spool: AuditSpool,
    emitter: AuditEmitter,
}

impl AuditForwarder {
    /// `None` without a signing key. An incomplete or unusable setup is an error.
    pub fn from_config(config: &Config, client: &Client) -> Result<Option<Arc<Self>>, String> {
        let Some(secret) = &config.audit_emit_hmac_secret else {
            tracing::warn!("STOA_AUDIT_EMIT_HMAC_SECRET is not set: audit forwarding is off");
            return Ok(None);
        };
        let url = config
            .normalized_control_plane_url()
            .ok_or("Audit forwarding requires STOA_CONTROL_PLANE_URL")?;
        let emitter = AuditEmitter::new(client.clone(), url, secret)?;
        let spool = AuditSpool::open(SpoolConfig {
            dir: config.audit_spool_dir.clone(),
            capacity_bytes: config.audit_spool_capacity_bytes,
            segment_bytes: config.audit_spool_segment_bytes,
            high_water_pct: config.audit_spool_high_water_pct,
        })
        .map_err(|err| err.to_string())?;
        Ok(Some(Arc::new(Self { spool, emitter })))
    }

    /// Store the event on disk. The caller must not act on the decision if this fails.
    pub async fn record(self: &Arc<Self>, event: AuditEvent) -> io::Result<()> {
        let this = Arc::clone(self);
        tokio::task::spawn_blocking(move || this.spool.append(event))
            .await?
            .map_err(|err| {
                declare_gap("queue_unavailable", &err.to_string());
                io::Error::other(err)
            })
    }

    pub fn queued(&self) -> usize {
        self.spool.depth()
    }

    pub fn is_over_high_water(&self) -> bool {
        self.spool.is_over_high_water()
    }

    /// Forward events for the life of the process, slowing down while they are not accepted.
    pub async fn run(self: Arc<Self>) {
        let mut delay = IDLE_DELAY;
        loop {
            match self.emitter.drain(&self.spool).await {
                Ok(accepted) => {
                    if delay > IDLE_DELAY {
                        tracing::info!(event = "audit_chain_resumed", accepted);
                    }
                    delay = IDLE_DELAY;
                }
                Err(err) => {
                    delay = (delay * 2).min(MAX_DELAY);
                    let (queued, retry_secs) = (self.queued(), delay.as_secs());
                    tracing::warn!(error = %err, queued, retry_secs, "Audit events stay queued");
                }
            }
            let oldest = self.spool.oldest_age().unwrap_or_default();
            metrics::AUDIT_SPOOL_DEPTH.set(self.queued() as f64);
            metrics::AUDIT_SPOOL_OLDEST_AGE_SECONDS.set(oldest.as_secs_f64());
            tokio::time::sleep(delay).await;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use wiremock::{matchers::path, Mock, MockServer, ResponseTemplate};

    fn event() -> AuditEvent {
        serde_json::from_value(serde_json::json!({
            "source": "stoa-gateway", "event_type": "TOOL_CALL_DECISION", "decision": "deny",
            "reason": "permission_absent", "resource_type": "mcp_tool", "resource_id": "tool",
            "tenant_id": uuid::Uuid::from_u128(1), "tool_call_id": uuid::Uuid::from_u128(2),
            "correlation_id": uuid::Uuid::from_u128(3), "occurred_at": chrono::Utc::now(),
            "details": {},
        }))
        .unwrap()
    }

    #[tokio::test]
    async fn queued_events_survive_a_restart_and_are_sent_after_an_outage() {
        let server = MockServer::start().await;
        for (status, times, priority) in [(503, 1, 1), (202, 2, 2)] {
            Mock::given(path("/v1/internal/audit/emit"))
                .respond_with(ResponseTemplate::new(status))
                .up_to_n_times(times)
                .with_priority(priority)
                .expect(times)
                .mount(&server)
                .await;
        }
        let dir = tempfile::tempdir().unwrap();
        let config = Config {
            audit_emit_hmac_secret: Some("unit-test-key".into()),
            control_plane_url: Some(server.uri()),
            audit_spool_dir: dir.path().into(),
            ..Config::default()
        };
        let open = || {
            AuditForwarder::from_config(&config, &Client::new())
                .unwrap()
                .unwrap()
        };
        let stopped = open();
        stopped.record(event()).await.unwrap();
        stopped.record(event()).await.unwrap();
        drop(stopped);

        let forwarder = open();
        assert_eq!(forwarder.queued(), 2);
        let task = tokio::spawn(forwarder.clone().run());
        let sent = async {
            while forwarder.queued() > 0 {
                tokio::time::sleep(Duration::from_millis(20)).await;
            }
        };
        tokio::time::timeout(Duration::from_secs(10), sent)
            .await
            .unwrap();
        task.abort();
    }

    #[test]
    fn an_incomplete_configuration_stops_the_start() {
        let dir = tempfile::tempdir().unwrap();
        let file = tempfile::NamedTempFile::new().unwrap();
        let open = |secret: Option<&str>, url: Option<&str>, spool: &std::path::Path| {
            let config = Config {
                audit_emit_hmac_secret: secret.map(Into::into),
                control_plane_url: url.map(Into::into),
                audit_spool_dir: spool.into(),
                ..Config::default()
            };
            AuditForwarder::from_config(&config, &Client::new()).map(|f| f.is_some())
        };
        let (key, url) = (Some("unit-test-key"), Some("http://cp"));
        assert_eq!(open(key, url, dir.path()), Ok(true));
        assert_eq!(open(None, url, dir.path()), Ok(false));
        assert!(open(key, None, dir.path()).is_err());
        assert!(open(Some("REPLACE_FROM_VAULT"), url, dir.path()).is_err());
        assert!(open(key, url, file.path()).is_err());
    }
}
