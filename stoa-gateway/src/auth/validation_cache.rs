//! Shared lifetime rules for positive control-plane validations.

use chrono::{DateTime, NaiveDateTime, Utc};
use moka::{policy::EvictionPolicy, sync::Cache, Expiry};
use serde_json::Value;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};

fn timestamp(value: &Value) -> Result<Option<DateTime<Utc>>, &'static str> {
    if value.is_null() {
        return Ok(None);
    }
    // Subscription columns are UTC without a timezone. Also accept explicit offsets.
    let raw = value.as_str().ok_or("invalid_expiry")?;
    raw.parse::<DateTime<Utc>>()
        .or_else(|_| raw.parse::<NaiveDateTime>().map(|t| t.and_utc()))
        .map(Some)
        .map_err(|_| "invalid_expiry")
}

/// A limit checked on both clocks. UTC catches a forward correction or a suspended
/// machine, and monotonic time stops a backward correction from extending access.
#[derive(Debug, Clone, Copy)]
pub(super) struct Deadline {
    utc: DateTime<Utc>,
    // `None` when the date is too far away for the monotonic clock.
    instant: Option<Instant>,
}

impl Deadline {
    /// `start` and `now` are the same moment on each clock.
    pub fn new(utc: DateTime<Utc>, start: Instant, now: DateTime<Utc>) -> Self {
        let left = (utc - now).to_std().unwrap_or_default();
        Self {
            utc,
            instant: start.checked_add(left),
        }
    }

    pub fn reached(&self, instant: Instant, now: DateTime<Utc>) -> bool {
        now >= self.utc || self.instant.is_some_and(|end| instant >= end)
    }
}

#[derive(Clone)]
pub(super) struct Cached<T> {
    pub value: T,
    // Older control planes omit expires_at even for finite subscriptions.
    // Only explicit null means that there is no subscription deadline.
    pub cacheable: bool,
    asked_at: Instant,
    expires_at: Option<DateTime<Utc>>,
    deadline: Instant,
}

impl<T> Cached<T> {
    /// `asked_at` is taken before the request: the control plane may read the
    /// subscription just before a revocation and answer after it.
    pub fn from_response(
        value: T,
        response: &Value,
        asked_at: Instant,
        max_ttl: Duration,
    ) -> Result<Self, &'static str> {
        let now = Utc::now() - asked_at.elapsed();
        Self::at(value, response, asked_at, now, max_ttl)
    }

    fn at(
        value: T,
        response: &Value,
        start: Instant,
        now: DateTime<Utc>,
        max_ttl: Duration,
    ) -> Result<Self, &'static str> {
        let subscription = timestamp(&response["expires_at"])?;
        let grace = timestamp(&response["key_expires_at"])?;
        if response["using_previous_key"] == true && grace.is_none() {
            return Err("missing_grace_expiry");
        }
        let expires_at = subscription.into_iter().chain(grace).min();
        let ttl = expires_at.map_or(max_ttl, |end| {
            (end - now).to_std().unwrap_or_default().min(max_ttl)
        });
        Ok(Self {
            value,
            cacheable: response.get("expires_at").is_some(),
            asked_at: start,
            expires_at,
            deadline: start + ttl,
        })
    }

    // Moka uses monotonic time. Check UTC too, including just after an HTTP response,
    // so a forward clock correction or a suspended machine cannot extend access.
    pub fn is_live(&self) -> bool {
        self.live_at(Instant::now(), Utc::now())
    }

    fn live_at(&self, instant: Instant, now: DateTime<Utc>) -> bool {
        instant < self.deadline && self.expires_at.is_none_or(|end| now < end)
    }
}

/// Latest subscription revocation announced for each tenant.
///
/// An announcement refuses nothing by itself. It rules out the answers asked
/// before it, so the control plane decides again.
pub(super) struct Revocations {
    latest: Cache<String, Instant>,
    count: AtomicU64,
}

impl Revocations {
    /// No answer lives longer than `max_ttl`, so older announcements are useless.
    pub fn new(max_ttl: Duration) -> Self {
        Self {
            latest: Cache::builder()
                // The default policy may turn down a new tenant when full.
                .eviction_policy(EvictionPolicy::lru())
                .max_capacity(10_000)
                .time_to_live(max_ttl)
                .build(),
            count: AtomicU64::new(0),
        }
    }

    pub fn announce(&self, tenant_id: &str) {
        self.latest.insert(tenant_id.to_owned(), Instant::now());
        self.count.fetch_add(1, Ordering::Release);
    }

    /// Part of the key of shared lookups, so that a call made after an
    /// announcement never joins a lookup sent before it.
    pub fn count(&self) -> u64 {
        self.count.load(Ordering::Acquire)
    }

    /// Whether a stored answer is live and newer than the last announcement.
    pub fn allow<T>(&self, tenant_id: &str, entry: &Cached<T>) -> bool {
        let newer = |at| entry.asked_at > at;
        entry.is_live() && self.latest.get(tenant_id).is_none_or(newer)
    }
}

pub(super) struct ValidationExpiry;

impl<K, T> Expiry<K, Cached<T>> for ValidationExpiry {
    fn expire_after_create(&self, _: &K, entry: &Cached<T>, at: Instant) -> Option<Duration> {
        Some(entry.deadline.saturating_duration_since(at))
    }

    fn expire_after_update(
        &self,
        key: &K,
        entry: &Cached<T>,
        at: Instant,
        _: Option<Duration>,
    ) -> Option<Duration> {
        self.expire_after_create(key, entry, at)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn regression_first_deadline_wins_even_when_clocks_move() {
        let start = Instant::now();
        let now = "2026-01-01T00:00:00Z".parse::<DateTime<Utc>>().unwrap();
        let early = "2026-01-01T01:00:12+01:00";
        let late = "2026-01-01T00:01:00";
        for body in [
            json!({"expires_at": early}),
            json!({"expires_at": late, "using_previous_key": true, "key_expires_at": early}),
            json!({"expires_at": early, "using_previous_key": true, "key_expires_at": late}),
        ] {
            let entry = Cached::at((), &body, start, now, Duration::from_secs(300)).unwrap();
            let limit = Duration::from_secs(12);
            assert_eq!(
                ValidationExpiry.expire_after_create(&(), &entry, start),
                Some(limit)
            );
            assert!(entry.live_at(start, now + Duration::from_secs(11)));
            assert!(!entry.live_at(start, now + limit));
            assert!(!entry.live_at(start + limit, now - limit));
        }
    }

    #[test]
    fn regression_cab3316_default_grant_expires_five_seconds_after_lookup_started() {
        let start = Instant::now();
        let now = Utc::now();
        let ttl = Duration::from_secs(crate::config::Config::default().subscription_cache_ttl_secs);
        let entry = Cached::at((), &json!({"expires_at": null}), start, now, ttl).unwrap();
        let delay = Duration::from_millis(250);
        let limit = Duration::from_secs(5);
        assert_eq!(
            ValidationExpiry.expire_after_create(&(), &entry, start + delay),
            Some(limit - delay)
        );
        let before = limit - Duration::from_millis(1);
        assert!(entry.live_at(start + before, now + before));
        assert!(!entry.live_at(start + limit, now + limit));
    }

    #[test]
    fn regression_ttl_is_a_non_sliding_upper_bound() {
        let start = Instant::now();
        let now = Utc::now();
        let ttl = Duration::from_secs(10);
        for end in [None, Some(now + Duration::from_secs(600))] {
            let entry = Cached::at((), &json!({"expires_at": end}), start, now, ttl).unwrap();
            assert!(entry.live_at(start + Duration::from_secs(9), now));
            assert!(!entry.live_at(start + ttl, now));
        }
    }
}
