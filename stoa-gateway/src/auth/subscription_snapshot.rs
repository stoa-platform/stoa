//! Local registry of the OAuth2 subscriptions this gateway may accept (CAB-3221).
//!
//! The control plane exports a complete, numbered and hashed snapshot. It is checked
//! as a whole before it replaces the previous one, and a decision then reads a single
//! state without network or disk access. Without a recent valid snapshot, no client is
//! accepted.

mod file;

use super::{subscription::SubscriptionInfo, validation_cache::Deadline};
use arc_swap::ArcSwapOption;
use chrono::{DateTime, Utc};
use parking_lot::Mutex;
use serde::{Deserialize, Deserializer};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::io::ErrorKind;
use std::num::{NonZeroU32, NonZeroU64};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant};
use thiserror::Error;
use uuid::Uuid;

/// The clocks of two hosts never agree exactly. A small lead of the control plane is
/// accepted, and the grace period then starts at reception.
const MAX_CLOCK_LEAD: Duration = Duration::from_secs(30);

/// Largest accepted snapshot: about 90,000 subscriptions.
pub const MAX_BYTES: usize = 32 * 1024 * 1024;

const PROFILES: [&str; 4] = [
    "oauth2_public",
    "oauth2_confidential",
    "fapi_baseline",
    "fapi_advanced",
];

/// Why a snapshot was turned down. No variant carries its content.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Error)]
pub enum SnapshotError {
    #[error("the snapshot is malformed")]
    Malformed,
    #[error("the snapshot does not match its hash")]
    HashMismatch,
    #[error("the snapshot is for another gateway")]
    WrongGateway,
    #[error("the snapshot is dated in the future")]
    FutureDate,
    #[error("the snapshot is older than the grace period")]
    Expired,
    #[error("the snapshot has an inconsistent entry")]
    InvalidEntry,
    #[error("the snapshot is too large")]
    TooLarge,
    #[error("the snapshot is used but could not be saved: {0}")]
    NotSaved(ErrorKind),
    #[error("the saved snapshot could not be read: {0}")]
    NotRead(ErrorKind),
    #[error("the saved snapshot is not a regular file private to its owner")]
    UnsafeFile,
}

/// Why a client is not accepted.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Error)]
pub enum Refusal {
    #[error("no subscription snapshot is loaded")]
    Missing,
    #[error("the subscription snapshot is older than the grace period")]
    Expired,
    #[error("no active subscription")]
    NotSubscribed,
}

// An unknown field could carry a restriction, so it is refused.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Snapshot {
    gateway_id: Uuid,
    generation: NonZeroU64,
    generated_at: DateTime<Utc>,
    subscriptions: Vec<Entry>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Entry {
    tenant_id: String,
    api_id: String,
    oauth_client_id: String,
    subscription_id: Uuid,
    security_profile: String,
    #[serde(deserialize_with = "nullable")]
    rate_limit: Option<NonZeroU32>,
    #[serde(deserialize_with = "nullable")]
    expires_at: Option<DateTime<Utc>>,
    #[serde(deserialize_with = "nullable")]
    key_expires_at: Option<DateTime<Utc>>,
    using_previous_key: bool,
}

/// Read a field that may be `null` but never absent.
fn nullable<'de, D, T>(deserializer: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    Option::deserialize(deserializer)
}

struct Grant {
    info: Arc<SubscriptionInfo>,
    ends: Option<Deadline>,
}

struct State {
    generated_at: DateTime<Utc>,
    generation: NonZeroU64,
    grace_ends: Deadline,
    /// Tenant, then API, then OAuth2 client.
    grants: HashMap<String, HashMap<String, HashMap<String, Grant>>>,
}

/// The last valid snapshot of one gateway.
pub struct SubscriptionSnapshotRegistry {
    gateway_id: Uuid,
    grace: Duration,
    path: Option<PathBuf>,
    state: ArcSwapOption<State>,
    publication: Mutex<()>,
}

impl SubscriptionSnapshotRegistry {
    /// `grace` is the longest time a snapshot is used after its production.
    pub fn new(gateway_id: Uuid, grace: Duration) -> Self {
        Self {
            gateway_id,
            grace,
            path: None,
            state: ArcSwapOption::empty(),
            publication: Mutex::new(()),
        }
    }

    /// Save each published snapshot to this file.
    pub fn with_file(mut self, path: PathBuf) -> Self {
        self.path = Some(path);
        self
    }

    pub(crate) fn observation(&self) -> (u64, i64) {
        self.state.load().as_ref().map_or((0, -1), |s| {
            (
                s.generation.get(),
                (Utc::now() - s.generated_at).num_seconds().max(0),
            )
        })
    }

    pub fn gateway_id(&self) -> Uuid {
        self.gateway_id
    }

    /// Load the saved snapshot, with its original age. `false` means that there is none.
    /// This reads the disk: call it before the gateway serves requests.
    pub fn restore(&self) -> Result<bool, SnapshotError> {
        self.restore_at(Instant::now(), Utc::now())
    }

    fn restore_at(&self, instant: Instant, now: DateTime<Utc>) -> Result<bool, SnapshotError> {
        let Some(path) = &self.path else {
            return Ok(false);
        };
        match file::read(path)? {
            None => Ok(false),
            Some(body) => self.publish(self.check(&body, instant, now)?, || Ok(())),
        }
    }

    /// Check a snapshot, publish it and save it. `false` means that it is not newer than
    /// the current one, which keeps its age. After an error, the current one stays too,
    /// except [`SnapshotError::NotSaved`]: the new one is used, but a restart would load
    /// the last one that was saved.
    /// This may write to the disk: do not call it from an async task.
    pub fn apply(&self, body: &[u8]) -> Result<bool, SnapshotError> {
        self.apply_at(body, Instant::now(), Utc::now())
    }

    fn apply_at(
        &self,
        body: &[u8],
        instant: Instant,
        now: DateTime<Utc>,
    ) -> Result<bool, SnapshotError> {
        let next = self.check(body, instant, now)?;
        self.publish(next, || match &self.path {
            None => Ok(()),
            Some(path) => {
                file::write(path, body).map_err(|error| SnapshotError::NotSaved(error.kind()))
            }
        })
    }

    /// The lock covers the save, so that the file never goes back to an older generation.
    fn publish(
        &self,
        next: State,
        save: impl FnOnce() -> Result<(), SnapshotError>,
    ) -> Result<bool, SnapshotError> {
        let _one_at_a_time = self.publication.lock();
        let current = self.state.load();
        if (current.as_ref()).is_some_and(|state| state.generation >= next.generation) {
            return Ok(false);
        }
        // First in memory: a full disk must not delay a revocation.
        self.state.store(Some(Arc::new(next)));
        save().map(|()| true)
    }

    fn check(
        &self,
        body: &[u8],
        instant: Instant,
        now: DateTime<Utc>,
    ) -> Result<State, SnapshotError> {
        if body.len() > MAX_BYTES {
            return Err(SnapshotError::TooLarge);
        }
        let snapshot = parse(body)?;
        if snapshot.gateway_id != self.gateway_id {
            return Err(SnapshotError::WrongGateway);
        }
        if snapshot.generated_at > now + MAX_CLOCK_LEAD {
            return Err(SnapshotError::FutureDate);
        }
        let grace_ends = Deadline::new(snapshot.generated_at.min(now) + self.grace, instant, now);
        if grace_ends.reached(instant, now) {
            return Err(SnapshotError::Expired);
        }
        let mut state = State {
            generated_at: snapshot.generated_at,
            generation: snapshot.generation,
            grace_ends,
            grants: HashMap::new(),
        };
        for entry in snapshot.subscriptions {
            state.add(entry, instant, now)?;
        }
        Ok(state)
    }

    /// Whether the client may call the API of this tenant now.
    pub fn decide(
        &self,
        tenant_id: &str,
        api_id: &str,
        oauth_client_id: &str,
    ) -> Result<Arc<SubscriptionInfo>, Refusal> {
        let key = (tenant_id, api_id, oauth_client_id);
        self.decide_at(key, Instant::now(), Utc::now())
    }

    fn decide_at(
        &self,
        (tenant_id, api_id, oauth_client_id): (&str, &str, &str),
        instant: Instant,
        now: DateTime<Utc>,
    ) -> Result<Arc<SubscriptionInfo>, Refusal> {
        let state = self.state.load();
        let state = state.as_ref().ok_or(Refusal::Missing)?;
        if state.grace_ends.reached(instant, now) {
            return Err(Refusal::Expired);
        }
        (state.grants.get(tenant_id))
            .and_then(|apis| apis.get(api_id)?.get(oauth_client_id))
            .filter(|grant| grant.ends.is_none_or(|end| !end.reached(instant, now)))
            .map(|grant| Arc::clone(&grant.info))
            .ok_or(Refusal::NotSubscribed)
    }
}

impl State {
    fn add(
        &mut self,
        entry: Entry,
        instant: Instant,
        now: DateTime<Utc>,
    ) -> Result<(), SnapshotError> {
        let names = [&entry.tenant_id, &entry.api_id, &entry.oauth_client_id];
        if names.iter().any(|name| name.is_empty())
            || !PROFILES.contains(&entry.security_profile.as_str())
            || entry.using_previous_key != entry.key_expires_at.is_some()
        {
            return Err(SnapshotError::InvalidEntry);
        }
        let ends = entry.expires_at.into_iter().chain(entry.key_expires_at);
        let grant = Grant {
            ends: ends.min().map(|end| Deadline::new(end, instant, now)),
            info: Arc::new(SubscriptionInfo {
                valid: true,
                subscription_id: entry.subscription_id.to_string(),
                tenant_id: entry.tenant_id.clone(),
                api_id: entry.api_id.clone(),
                oauth_client_id: entry.oauth_client_id.clone(),
                rate_limit: entry.rate_limit.map(NonZeroU32::get),
                security_profile: entry.security_profile,
            }),
        };
        let apis = self.grants.entry(entry.tenant_id).or_default();
        let clients = apis.entry(entry.api_id).or_default();
        match clients.insert(entry.oauth_client_id, grant) {
            None => Ok(()),
            Some(_) => Err(SnapshotError::InvalidEntry),
        }
    }
}

/// Check the hash, which covers every other field in canonical JSON: sorted keys,
/// compact output, UTF-8. The control plane freezes the same bytes in its tests.
fn parse(body: &[u8]) -> Result<Snapshot, SnapshotError> {
    let mut value: Value = serde_json::from_slice(body).map_err(|_| SnapshotError::Malformed)?;
    let claimed = (value.as_object_mut())
        .and_then(|fields| fields.remove("sha256"))
        .ok_or(SnapshotError::Malformed)?;
    value.sort_all_objects();
    if claimed != sha256_hex(&value) {
        return Err(SnapshotError::HashMismatch);
    }
    serde_json::from_value(value).map_err(|_| SnapshotError::Malformed)
}

fn sha256_hex(value: &Value) -> String {
    let digest = Sha256::digest(value.to_string());
    digest.iter().map(|byte| format!("{byte:02x}")).collect()
}

#[cfg(test)]
pub(crate) mod tests;
