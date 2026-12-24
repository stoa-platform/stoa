// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

//! Sends spooled audit events to the Control Plane, oldest first and at least once.

use aws_lc_rs::hmac;
use reqwest::{header, Client};
use sha2::{Digest, Sha256};
use thiserror::Error;

use super::{AuditEvent, AuditSpool};
use crate::metrics;

const EMIT_PATH: &str = "/v1/internal/audit/emit";
const BATCH: usize = 100;

#[derive(Debug, Error)]
pub enum EmitError {
    /// The event stays queued and is sent again later.
    #[error("Control Plane did not accept the audit event: {0}")]
    Retry(String),
    /// The Control Plane will never accept this event.
    #[error("Control Plane refused the audit event with HTTP {0}")]
    Refused(u16),
}

pub struct AuditEmitter {
    client: Client,
    url: String,
    key: hmac::Key,
}

impl AuditEmitter {
    /// `secret` must be the Control Plane's `INTERNAL_AUDIT_HMAC_SECRET`, byte for byte.
    pub fn new(client: Client, base_url: &str, secret: &str) -> Result<Self, &'static str> {
        if secret.trim().is_empty() || secret.trim() == "REPLACE_FROM_VAULT" {
            return Err("Audit HMAC secret is empty or still a placeholder");
        }
        Ok(Self {
            client,
            url: format!("{}{EMIT_PATH}", base_url.trim().trim_end_matches('/')),
            key: hmac::Key::new(hmac::HMAC_SHA256, secret.as_bytes()),
        })
    }

    fn sign(&self, timestamp: i64, body: &[u8]) -> String {
        let body = hex(&Sha256::digest(body));
        let input = format!("{timestamp}\nPOST\n{EMIT_PATH}\n{body}");
        hex(hmac::sign(&self.key, input.as_bytes()).as_ref())
    }

    pub async fn emit(&self, event: &AuditEvent) -> Result<(), EmitError> {
        let body = serde_json::to_vec(event).map_err(|err| EmitError::Retry(err.to_string()))?;
        let timestamp = chrono::Utc::now().timestamp();
        let signature = format!("HMAC-SHA256 {}", self.sign(timestamp, &body));
        let response = self
            .client
            .post(&self.url)
            .header(header::CONTENT_TYPE, "application/json")
            .header(header::AUTHORIZATION, signature)
            .header("Idempotency-Key", event.idempotency_key.to_string())
            .header("X-Timestamp", timestamp)
            .body(body)
            .send()
            .await
            .map_err(|err| EmitError::Retry(err.without_url().to_string()))?;
        match response.status().as_u16() {
            202 => Ok(()),
            status @ (413 | 422) => Err(EmitError::Refused(status)),
            status => Err(EmitError::Retry(format!("HTTP {status}"))),
        }
    }

    /// Send queued events until the queue is empty or one of them has to wait.
    /// Returns how many events the Control Plane accepted.
    pub async fn drain(&self, spool: &AuditSpool) -> Result<usize, EmitError> {
        let mut accepted = 0;
        loop {
            let batch = spool.drain_oldest(BATCH);
            if batch.is_empty() {
                return Ok(accepted);
            }
            for (cursor, event) in batch {
                match self.emit(&event).await {
                    Ok(()) => accepted += 1,
                    Err(EmitError::Refused(status)) => {
                        let key = event.idempotency_key;
                        declare_gap("refused", &format!("HTTP {status} for event {key}"));
                    }
                    Err(err) => return Err(err),
                }
                spool
                    .ack(cursor)
                    .map_err(|err| EmitError::Retry(err.to_string()))?;
            }
        }
    }
}

/// Report an event that will never reach the Control Plane. Never drop one silently.
pub(crate) fn declare_gap(reason: &str, detail: &str) {
    metrics::AUDIT_GAPS_TOTAL.with_label_values(&[reason]).inc();
    tracing::error!(event = "audit_gap_declared", reason, detail);
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::audit::{AuditDecision, SpoolConfig};
    use serde_json::{json, Value};
    use uuid::Uuid;
    use wiremock::{matchers::path, Mock, MockServer, Request, ResponseTemplate};

    const KEY: &str = "unit-test-key";

    fn event(tool: &str) -> AuditEvent {
        AuditEvent {
            idempotency_key: Uuid::new_v4(),
            source: "stoa-gateway".into(),
            event_type: "TOOL_CALL_DECISION".into(),
            decision: AuditDecision::Deny,
            reason: "approval_required".into(),
            tenant_id: Uuid::from_u128(1),
            actor_id: None,
            session_id: None,
            resource_type: "mcp_tool".into(),
            resource_id: tool.into(),
            tool_call_id: Uuid::from_u128(2),
            approval_id: None,
            policy_version: Some("3".into()),
            correlation_id: Uuid::from_u128(4),
            occurred_at: chrono::Utc::now(),
            details: json!({"client": "client-a"}),
        }
    }

    fn spool(dir: &tempfile::TempDir, tools: &[&str]) -> AuditSpool {
        let spool = AuditSpool::open(SpoolConfig {
            dir: dir.path().into(),
            capacity_bytes: 65_536,
            tenant_capacity_bytes: 65_536,
            segment_bytes: 4096,
            high_water_pct: 80,
        })
        .unwrap();
        for tool in tools {
            spool.append(event(tool)).unwrap();
        }
        spool
    }

    fn emitter(server: &MockServer) -> AuditEmitter {
        AuditEmitter::new(Client::new(), &format!("{}/", server.uri()), KEY).unwrap()
    }

    /// Answer with `statuses` in order, then 202.
    async fn control_plane(statuses: &[u16]) -> MockServer {
        let server = MockServer::start().await;
        for (index, status) in statuses.iter().enumerate() {
            Mock::given(path(EMIT_PATH))
                .respond_with(ResponseTemplate::new(*status))
                .up_to_n_times(1)
                .with_priority(index as u8 + 1)
                .mount(&server)
                .await;
        }
        Mock::given(path(EMIT_PATH))
            .respond_with(ResponseTemplate::new(202))
            .with_priority(100)
            .mount(&server)
            .await;
        server
    }

    fn sent(requests: &[Request]) -> Vec<(String, String)> {
        requests
            .iter()
            .map(|r| {
                let body: Value = serde_json::from_slice(&r.body).unwrap();
                let key = r.headers["idempotency-key"].to_str().unwrap();
                (body["resource_id"].as_str().unwrap().into(), key.into())
            })
            .collect()
    }

    #[test]
    fn signature_matches_the_control_plane_formula() {
        // Computed with Python as in control-plane-api/src/auth/internal_hmac.py.
        let emitter = AuditEmitter::new(Client::new(), "http://cp", KEY).unwrap();
        assert_eq!(
            emitter.sign(1_700_000_000, br#"{"a":1}"#),
            "edd95863284e9e95bde944bd6f49a0db5d3c5346dc6b409afcc56932b63a958c"
        );
        for key in ["", "  ", "REPLACE_FROM_VAULT"] {
            assert!(AuditEmitter::new(Client::new(), "http://cp", key).is_err());
        }
    }

    #[tokio::test]
    async fn emitted_request_matches_the_control_plane_schema() {
        let server = control_plane(&[]).await;
        let (emitter, event) = (emitter(&server), event("tool-1"));
        emitter.emit(&event).await.unwrap();

        let requests = server.received_requests().await.unwrap();
        let request = &requests[0];
        let header = |name: &str| request.headers[name].to_str().unwrap();
        let timestamp: i64 = header("x-timestamp").parse().unwrap();
        assert!((chrono::Utc::now().timestamp() - timestamp).abs() < 60);
        assert_eq!(
            header("authorization"),
            format!("HMAC-SHA256 {}", emitter.sign(timestamp, &request.body))
        );
        assert_eq!(header("idempotency-key"), event.idempotency_key.to_string());
        // The endpoint forbids unknown fields and requires every one of these.
        let body: Value = serde_json::from_slice(&request.body).unwrap();
        let mut fields: Vec<_> = body.as_object().unwrap().keys().cloned().collect();
        fields.sort();
        let expected = "actor_id approval_id correlation_id decision details event_type \
             occurred_at policy_version reason resource_id resource_type session_id source \
             tenant_id tool_call_id";
        assert_eq!(fields.join(" "), expected);
        assert!(body["occurred_at"].as_str().unwrap().ends_with('Z'));
    }

    #[tokio::test]
    async fn unaccepted_events_stay_queued_in_order_with_the_same_key() {
        for status in [200, 302, 401, 404, 429, 500, 503] {
            let server = control_plane(&[status]).await;
            let dir = tempfile::tempdir().unwrap();
            let spool = spool(&dir, &["tool-1", "tool-2"]);
            let emitter = emitter(&server);

            let first = emitter.drain(&spool).await;
            assert!(matches!(first, Err(EmitError::Retry(_))), "{status}");
            assert_eq!(spool.depth(), 2, "{status}");
            assert_eq!(emitter.drain(&spool).await.unwrap(), 2);
            assert_eq!(spool.depth(), 0);

            let sent = sent(&server.received_requests().await.unwrap());
            let tools: Vec<_> = sent.iter().map(|(tool, _)| tool.as_str()).collect();
            assert_eq!(tools, ["tool-1", "tool-1", "tool-2"], "{status}");
            assert_eq!(sent[0].1, sent[1].1);
            assert_ne!(sent[1].1, sent[2].1);
        }
    }

    #[tokio::test]
    async fn refused_events_are_declared_and_do_not_block_the_queue() {
        let gaps = crate::metrics::AUDIT_GAPS_TOTAL.with_label_values(&["refused"]);
        let before = gaps.get();
        let server = control_plane(&[422]).await;
        let dir = tempfile::tempdir().unwrap();
        let spool = spool(&dir, &["tool-1", "tool-2"]);

        assert_eq!(emitter(&server).drain(&spool).await.unwrap(), 1);
        assert_eq!(spool.depth(), 0);
        assert_eq!(gaps.get(), before + 1);
    }
}
