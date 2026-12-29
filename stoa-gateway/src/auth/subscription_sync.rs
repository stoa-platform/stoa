//! Periodic download of the subscription snapshot (CAB-3221).
//!
//! The gateway asks for it on its own schedule: no user request triggers a download or
//! waits for one. After a failure, the registry keeps its current snapshot and its age.

use super::subscription_snapshot::{SnapshotError, SubscriptionSnapshotRegistry, MAX_BYTES};
use reqwest::StatusCode;
use std::sync::Arc;
use std::time::Duration;
use thiserror::Error;
use tokio::time::MissedTickBehavior;

/// Longest time for one attempt, from the connection to the end of the body.
const ATTEMPT_TIMEOUT: Duration = Duration::from_secs(15);

/// Why the snapshot was not updated. No variant carries an address, a key or content.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Error)]
pub enum SyncError {
    #[error("the control plane could not be reached")]
    Unreachable,
    #[error("the control plane took too long to answer")]
    TimedOut,
    #[error("the control plane answered with status {0}")]
    Status(u16),
    /// Each export has a new number, so this is never normal.
    #[error(
        "the control plane sent a generation that is not newer: after a database restore, \
         move the sequence subscription_snapshot_generation_seq forward"
    )]
    NotNewer,
    #[error(transparent)]
    Snapshot(#[from] SnapshotError),
    #[error("the check of the snapshot was interrupted")]
    Interrupted,
}

impl From<reqwest::Error> for SyncError {
    // The original error names the address. Keep its category only.
    fn from(error: reqwest::Error) -> Self {
        if error.is_timeout() {
            Self::TimedOut
        } else {
            Self::Unreachable
        }
    }
}

/// Keeps one registry up to date.
pub struct SubscriptionSync {
    pub(crate) registry: Arc<SubscriptionSnapshotRegistry>,
    pub(crate) metrics: crate::metrics::SnapshotMetrics,
    refresh: tokio::sync::Notify,
    started: std::sync::Once,
    interval: std::num::NonZeroU64,
    client: reqwest::Client,
    url: String,
    gateway_key: reqwest::header::HeaderValue,
    timeout: Duration,
}

impl SubscriptionSync {
    /// `client` must not follow redirects, which would send the gateway key elsewhere.
    pub(crate) fn new(
        registry: Arc<SubscriptionSnapshotRegistry>,
        client: reqwest::Client,
        control_plane_url: &str,
        mut gateway_key: reqwest::header::HeaderValue,
        interval: std::num::NonZeroU64,
    ) -> Self {
        let url = format!(
            "{}/v1/internal/gateways/{}/subscription-snapshot",
            control_plane_url.trim_end_matches('/'),
            registry.gateway_id()
        );
        gateway_key.set_sensitive(true);
        Self {
            interval,
            refresh: tokio::sync::Notify::new(),
            started: std::sync::Once::new(),
            metrics: Default::default(),
            registry,
            client,
            url,
            gateway_key,
            timeout: ATTEMPT_TIMEOUT,
        }
    }

    /// Download one snapshot and apply it.
    pub async fn pull(&self) -> Result<(), SyncError> {
        let result = self.download().await;
        if result.is_err() {
            self.metrics.failures.inc();
        }
        result
    }

    async fn download(&self) -> Result<(), SyncError> {
        let request = self.client.get(&self.url).timeout(self.timeout);
        let mut response = request
            .header("X-Gateway-Key", &self.gateway_key)
            .send()
            .await?;
        if response.status() != StatusCode::OK {
            return Err(SyncError::Status(response.status().as_u16()));
        }
        let mut body = Vec::new();
        while let Some(chunk) = response.chunk().await? {
            if body.len() + chunk.len() > MAX_BYTES {
                return Err(SnapshotError::TooLarge.into());
            }
            body.extend_from_slice(&chunk);
        }
        let registry = Arc::clone(&self.registry);
        // Checking and saving a large snapshot would hold up the other async tasks.
        match tokio::task::spawn_blocking(move || registry.apply(&body)).await {
            Ok(Ok(true)) => Ok(()),
            Ok(Ok(false)) => Err(SyncError::NotNewer),
            Ok(Err(error)) => Err(error.into()),
            Err(_) => Err(SyncError::Interrupted),
        }
    }

    /// One pending permit coalesces announcements, including those during a pull.
    pub(crate) fn request_refresh(&self) {
        self.refresh.notify_one();
    }

    pub(crate) fn start(self: &Arc<Self>) {
        self.started.call_once(|| {
            let every = Duration::from_secs(self.interval.get());
            tokio::spawn(self.clone().run(tokio::time::interval(every)));
        });
    }

    async fn run(self: Arc<Self>, mut ticks: tokio::time::Interval) {
        // After a slow attempt, wait for a whole period instead of catching up.
        ticks.set_missed_tick_behavior(MissedTickBehavior::Delay);
        let mut urgent = false;
        loop {
            tokio::select! {
                _ = self.refresh.notified() => urgent = true,
                _ = ticks.tick() => {},
                _ = tokio::time::sleep(Duration::from_secs(1)), if urgent => {},
            }
            // Only this task pulls. Keep retrying a failed announcement until
            // any pull succeeds, without moving the periodic deadline.
            match self.pull().await {
                Ok(()) => {
                    urgent = false;
                    tracing::debug!("Subscription snapshot updated");
                }
                Err(error) => tracing::warn!(%error, "Subscription snapshot not up to date"),
            }
        }
    }
}

#[cfg(test)]
mod tests;
