//! Subscription revocations and suspensions announced by the control plane.
//!
//! An announcement makes the gateway ask the control plane again at once. When
//! none arrives (no `kafka` feature, broker down), the validators still ask
//! again after the cache TTL or on the next scheduled snapshot pull.

use crate::state::AppState;
use rdkafka::consumer::{Consumer, StreamConsumer};
use rdkafka::{ClientConfig, Message};

const TOPIC: &str = "stoa.resource.lifecycle";

/// Tenant that lost a subscription, when `payload` announces a revocation or a
/// suspension. The gateway keeps no refusal of an inactive subscription, so a
/// reactivation needs no announcement.
///
/// Only the envelope is read. The control plane masks what looks like personal
/// data in the rest of the event, which alters most UUIDs: matching on the
/// subscription, client or API found there would miss revocations.
fn revoked_tenant(payload: &[u8]) -> Option<String> {
    #[derive(serde::Deserialize)]
    struct Envelope {
        r#type: String,
        tenant_id: String,
    }
    let event: Envelope = serde_json::from_slice(payload)
        .inspect_err(|_| tracing::warn!("Unreadable resource lifecycle event ignored"))
        .ok()?;
    matches!(
        event.r#type.as_str(),
        "resource-revoked" | "resource-suspended"
    )
    .then_some(event.tenant_id)
}

/// Apply announced revocations and suspensions to the subscription and API key caches.
pub fn start_revocation_consumer(state: &AppState) {
    let config = &state.config;
    // Without a control plane, there is no subscription to validate.
    if !config.kafka_enabled || config.normalized_control_plane_url().is_none() {
        return;
    }
    // A group per instance: each has its own caches and needs every announcement.
    let group = format!("stoa-gateway-revocations-{}", uuid::Uuid::new_v4());
    let consumer = ClientConfig::new()
        .set("bootstrap.servers", &config.kafka_brokers)
        .set("group.id", group)
        .set("enable.auto.commit", "false")
        .set("auto.offset.reset", "latest")
        // The first event creates the topic: look for it more often than the
        // default of five minutes.
        .set("topic.metadata.refresh.interval.ms", "10000")
        .create::<StreamConsumer>()
        .and_then(|consumer| consumer.subscribe(&[TOPIC]).map(|()| consumer));
    let consumer = match consumer {
        Ok(consumer) => consumer,
        Err(error) => {
            tracing::error!(%error, "Revocation consumer not started; scheduled refresh or cache TTL applies");
            return;
        }
    };

    let oauth = state.subscription_validator.clone();
    let keys = state.api_key_validator.clone();
    tokio::spawn(async move {
        loop {
            match consumer.recv().await {
                Ok(message) => {
                    if let Some(tenant) = message.payload().and_then(revoked_tenant) {
                        oauth.on_revocation(&tenant);
                        keys.on_revocation(&tenant);
                        tracing::info!(
                            tenant_id = %tenant,
                            "Subscription revocation or suspension received"
                        );
                    }
                }
                Err(error) => tracing::warn!(%error, "Revocation consumer error (continuing)"),
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use rdkafka::mocking::MockCluster;
    use rdkafka::producer::{FutureProducer, FutureRecord};
    use serde_json::json;
    use std::time::Duration;
    use wiremock::{matchers::path_regex, Mock, MockServer, ResponseTemplate};

    /// As published. The masking has altered the identifiers of the payload.
    const REVOKED: &str = r#"{"id": "evt-1", "type": "resource-revoked", "tenant_id": "demo",
        "payload": {"subscription_id": "074a9f9c-2c40-457b-*****8186-ea25****c425",
        "api_id": "ad34****d8e8-ba01-490f-a225-04dd02****64b7", "status": "revoked"}}"#;

    /// The control plane announces a suspension with the same envelope.
    fn suspended() -> String {
        REVOKED.replace("revoked", "suspended")
    }

    /// Accepts `lookups` requests, each after `delay` milliseconds, then refuses.
    async fn control_plane(lookups: u64, delay: u64) -> MockServer {
        let server = MockServer::start().await;
        let accepted = json!({"valid": true, "tenant_id": "demo", "api_id": "orders",
            "oauth_client_id": "caller", "security_profile": "oauth2_public", "subscription_id": "sub", "expires_at": null});
        let accepted = ResponseTemplate::new(200).set_body_json(accepted);
        let validation = || Mock::given(path_regex("validate-(subscription|key)$"));
        validation()
            .respond_with(accepted.set_delay(Duration::from_millis(delay)))
            .up_to_n_times(lookups)
            .mount(&server)
            .await;
        let refused = validation().respond_with(ResponseTemplate::new(403));
        refused.mount(&server).await;
        server
    }

    fn gateway(control_plane: &MockServer, brokers: &str) -> AppState {
        AppState::new(crate::config::Config {
            control_plane_url: Some(control_plane.uri()),
            kafka_enabled: true,
            kafka_brokers: brokers.to_owned(),
            subscription_cache_ttl_secs: 300,
            ..Default::default()
        })
    }

    /// Whether the gateway accepts an OAuth client and a consumer key.
    async fn accepted(gateway: &AppState) -> [bool; 2] {
        let (oauth, key) = tokio::join!(
            gateway
                .subscription_validator
                .validate("demo", "caller", "orders"),
            gateway.api_key_validator.validate("consumer")
        );
        [oauth.is_ok(), key.is_ok()]
    }

    fn announce(gateway: &AppState, tenant: &str) {
        gateway.subscription_validator.on_revocation(tenant);
        gateway.api_key_validator.on_revocation(tenant);
    }

    #[test]
    fn regression_cab3316_masked_revocation_still_names_its_tenant() {
        for event in [REVOKED, &suspended()] {
            assert_eq!(revoked_tenant(event.as_bytes()).as_deref(), Some("demo"));
        }
        let [extended, reactivated] = ["resource-ttl-extended", "resource-reactivated"]
            .map(|other| REVOKED.replace("resource-revoked", other));
        for ignored in [&extended, &reactivated, "{}", "not json"] {
            assert_eq!(revoked_tenant(ignored.as_bytes()), None, "{ignored}");
        }
    }

    #[tokio::test]
    async fn regression_cab3316_announced_revocation_applies_before_the_cache_ttl() {
        let control_plane = control_plane(4, 0).await;
        let gateway = gateway(&control_plane, "");
        // (announced tenant, still accepted, control plane requests so far)
        for (tenant, allowed, requests) in [
            ("none", true, 2),
            ("other", true, 2),
            // Another subscription of the tenant: these two stay valid and cached.
            ("demo", true, 4),
            ("other", true, 4),
            ("demo", false, 6),
        ] {
            announce(&gateway, tenant);
            assert_eq!(accepted(&gateway).await, [allowed; 2], "{tenant}");
            let sent = control_plane.received_requests().await.unwrap().len();
            assert_eq!(sent, requests, "{tenant}");
        }
    }

    /// The control plane may read a subscription just before its revocation and
    /// answer just after the announcement.
    #[tokio::test]
    async fn regression_cab3316_calls_after_a_revocation_ignore_earlier_lookups() {
        let control_plane = control_plane(2, 300).await;
        let gateway = gateway(&control_plane, "");
        let announced = async {
            tokio::time::sleep(Duration::from_millis(100)).await;
            announce(&gateway, "demo");
            assert_eq!(accepted(&gateway).await, [false; 2]);
        };
        let (early, ()) = tokio::join!(accepted(&gateway), announced);
        assert_eq!(early, [true; 2]);
        assert_eq!(accepted(&gateway).await, [false; 2]);
    }

    /// Publishes `event` until each of two gateways refuses what it had cached.
    async fn assert_every_gateway_applies(event: &str) {
        let cluster = MockCluster::new(1).unwrap();
        let brokers = cluster.bootstrap_servers();
        // One lookup per validator and per gateway, then the subscription is revoked.
        let control_plane = control_plane(4, 0).await;
        let gateways = [(); 2].map(|()| gateway(&control_plane, &brokers));
        for gateway in &gateways {
            start_revocation_consumer(gateway);
            assert_eq!(accepted(gateway).await, [true; 2]);
        }

        let producer: FutureProducer = ClientConfig::new()
            .set("bootstrap.servers", &brokers)
            .create()
            .unwrap();
        let refused = async {
            for gateway in &gateways {
                while accepted(gateway).await != [false; 2] {
                    // Consumers join in the background: announce until both have.
                    let record = FutureRecord::to(TOPIC).key("demo").payload(event);
                    producer.send(record, Duration::from_secs(5)).await.unwrap();
                    tokio::time::sleep(Duration::from_millis(100)).await;
                }
            }
        };
        let heard = tokio::time::timeout(Duration::from_secs(30), refused).await;
        assert!(heard.is_ok(), "a gateway missed the announcement");
    }

    #[tokio::test]
    async fn regression_cab3316_every_gateway_applies_an_announced_revocation() {
        assert_every_gateway_applies(REVOKED).await;
    }

    #[tokio::test]
    async fn regression_cab3316_announced_suspension_applies_before_the_cache_ttl() {
        assert_every_gateway_applies(&suspended()).await;
    }
}
