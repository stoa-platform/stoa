use super::*;
use serde_json::json;

mod file;

const API: &str = "00000000-0000-0000-0000-0000000000a1";
const CLIENT: &str = "client-é \"東京\"\n";
const KEY: (&str, &str, &str) = ("acme", API, CLIENT);
const GRACE: Duration = Duration::from_secs(900);

// Same bytes and hash as control-plane-api/tests/test_subscription_snapshot.py.
const CANONICAL: &str = concat!(
    r#"{"gateway_id":"00000000-0000-0000-0000-0000000000f1","generated_at":"2026-12-28T10:00:00.000000Z","#,
    r#""generation":7,"subscriptions":[{"api_id":"00000000-0000-0000-0000-0000000000a1","#,
    r#""expires_at":"2027-01-02T03:04:05.000600Z","key_expires_at":null,"#,
    r#""oauth_client_id":"client-é \"東京\"\n","rate_limit":5,"security_profile":"fapi_advanced","#,
    r#""subscription_id":"00000000-0000-0000-0000-000000000001","tenant_id":"acme","using_previous_key":false}]}"#,
);
const HASH: &str = "6b4d5e0b008845995475bb7233627bd0f205ae616bfc60b57b4b26c61b330027";

fn registry() -> SubscriptionSnapshotRegistry {
    SubscriptionSnapshotRegistry::new(Uuid::from_u128(0xf1), GRACE)
}

fn at(time: &str) -> DateTime<Utc> {
    format!("2026-12-28T{time}Z").parse().unwrap()
}

pub(crate) fn vector() -> Value {
    serde_json::from_str(CANONICAL).unwrap()
}

/// The body sent by the control plane for these fields.
pub(crate) fn sealed(mut value: Value) -> Vec<u8> {
    value.sort_all_objects();
    let hash = sha256_hex(&value);
    value["sha256"] = hash.into();
    value.to_string().into_bytes()
}

pub(crate) fn publish(registry: &SubscriptionSnapshotRegistry, value: Value, now: DateTime<Utc>) {
    assert_eq!(
        registry.apply_at(&sealed(value), Instant::now(), now),
        Ok(true)
    );
}

fn generation(number: u64, generated_at: &str) -> Value {
    let mut value = vector();
    value["generation"] = number.into();
    value["generated_at"] = json!(at(generated_at));
    value
}

#[test]
fn regression_cab3221_frozen_vector_is_accepted() {
    assert_eq!(sha256_hex(&vector()), HASH);
    let (registry, start, now) = (registry(), Instant::now(), at("10:00:01"));
    assert_eq!(
        registry.decide_at(KEY, start, now).unwrap_err(),
        Refusal::Missing
    );
    let body = CANONICAL.replacen('{', &format!(r#"{{"sha256":"{HASH}","#), 1);
    assert_eq!(registry.apply_at(body.as_bytes(), start, now), Ok(true));
    let info = registry.decide_at(KEY, start, now).unwrap();
    assert_eq!(info.subscription_id, Uuid::from_u128(1).to_string());
    assert_eq!(info.security_profile, "fapi_advanced");
    assert_eq!((info.valid, info.rate_limit), (true, Some(5)));

    for (from, to) in [
        ("acme", "evil"),
        (":5,", ":6,"),
        ("false", "true"),
        ("05.0006", "06.0006"),
    ] {
        let edited = body.replacen(from, to, 1);
        assert_ne!(edited, body);
        assert_eq!(
            registry.apply_at(edited.as_bytes(), start, now),
            Err(SnapshotError::HashMismatch)
        );
    }
}

#[test]
fn regression_cab3221_only_the_exact_client_is_accepted() {
    let (registry, start, now) = (registry(), Instant::now(), at("10:00:01"));
    let mut value = vector();
    let mut other = value["subscriptions"][0].clone();
    other["tenant_id"] = "globex".into();
    other["subscription_id"] = json!(Uuid::from_u128(2));
    value["subscriptions"].as_array_mut().unwrap().push(other);
    registry.apply_at(&sealed(value), start, now).unwrap();
    let globex = registry.decide_at(("globex", API, CLIENT), start, now);
    assert_eq!(
        globex.unwrap().subscription_id,
        Uuid::from_u128(2).to_string()
    );
    for key in [
        ("other", API, CLIENT),
        ("acme", "payments", CLIENT),
        ("acme", API, "client"),
        ("ACME", API, CLIENT),
        ("acme", "", CLIENT),
        (CLIENT, API, "acme"),
    ] {
        assert_eq!(
            registry.decide_at(key, start, now).unwrap_err(),
            Refusal::NotSubscribed
        );
    }
}

#[test]
fn regression_cab3221_invalid_snapshot_never_replaces_the_current_one() {
    let (registry, start, now) = (registry(), Instant::now(), at("10:00:01"));
    registry.apply_at(&sealed(vector()), start, now).unwrap();
    let refused = |body: &[u8]| registry.apply_at(body, start, now).unwrap_err();
    let edited = |edit: &dyn Fn(&mut Value)| {
        let mut value = generation(8, "10:00:00");
        edit(&mut value);
        refused(&sealed(value))
    };
    let entry = |field: &'static str, to: Value| {
        edited(&|value| value["subscriptions"][0][field] = to.clone())
    };

    let whole = sealed(generation(8, "10:00:00"));
    assert_eq!(refused(&whole[..whole.len() - 9]), SnapshotError::Malformed);
    assert_eq!(refused(CANONICAL.as_bytes()), SnapshotError::Malformed);
    assert_eq!(
        edited(&|value| value["gateway_id"] = json!(Uuid::from_u128(0xf2))),
        SnapshotError::WrongGateway
    );
    for (field, to) in [
        ("generation", json!(0)),
        ("generated_at", Value::Null),
        ("extra", json!(1)),
    ] {
        assert_eq!(
            edited(&|value| value[field] = to.clone()),
            SnapshotError::Malformed
        );
    }
    for field in ["rate_limit", "expires_at", "key_expires_at", "tenant_id"] {
        let absent = edited(&|value| {
            (value["subscriptions"][0].as_object_mut().unwrap()).remove(field);
        });
        assert_eq!(absent, SnapshotError::Malformed, "{field}");
    }
    assert_eq!(entry("rate_limit", json!(0)), SnapshotError::Malformed);
    assert_eq!(entry("restriction", json!(1)), SnapshotError::Malformed);
    for (field, to) in [
        ("tenant_id", json!("")),
        ("oauth_client_id", json!("")),
        ("security_profile", json!("api_key")),
        ("using_previous_key", json!(true)),
        ("key_expires_at", json!("2027-01-01T00:00:00Z")),
    ] {
        assert_eq!(entry(field, to), SnapshotError::InvalidEntry, "{field}");
    }
    let duplicate = edited(&|value| {
        let entry = value["subscriptions"][0].clone();
        value["subscriptions"].as_array_mut().unwrap().push(entry);
    });
    assert_eq!(duplicate, SnapshotError::InvalidEntry);
    assert!(registry.decide_at(KEY, start, now).is_ok());
}

#[test]
fn regression_cab3221_only_a_newer_generation_is_published() {
    let (registry, start) = (registry(), Instant::now());
    let later = Duration::from_secs(600);
    registry
        .apply_at(&sealed(vector()), start, at("10:00:00"))
        .unwrap();
    for number in [6, 7] {
        let mut old = generation(number, "10:10:00");
        old["subscriptions"] = json!([]);
        assert_eq!(
            registry.apply_at(&sealed(old), start + later, at("10:10:00")),
            Ok(false)
        );
    }
    // The ignored snapshots changed neither the clients nor the age.
    let almost = (start + GRACE - Duration::from_secs(1), at("10:14:59"));
    assert!(registry.decide_at(KEY, almost.0, almost.1).is_ok());
    assert_eq!(
        registry
            .decide_at(KEY, start + GRACE, at("10:15:00"))
            .unwrap_err(),
        Refusal::Expired
    );

    // A newer and empty snapshot is valid: it revokes every client at once.
    let mut empty = generation(8, "10:10:00");
    empty["subscriptions"] = json!([]);
    assert_eq!(
        registry.apply_at(&sealed(empty), start + later, at("10:10:00")),
        Ok(true)
    );
    assert_eq!(
        registry
            .decide_at(KEY, start + later, at("10:10:00"))
            .unwrap_err(),
        Refusal::NotSubscribed
    );
}

#[test]
fn regression_cab3221_clocks_never_extend_the_grace_period() {
    let start = Instant::now();
    let refusal = |registry: &SubscriptionSnapshotRegistry, instant, now| {
        registry.decide_at(KEY, instant, now).err()
    };
    // Loaded 10 minutes after its production: 5 minutes are left.
    let registry_ = registry();
    let left = Duration::from_secs(300);
    registry_
        .apply_at(&sealed(vector()), start, at("10:10:00"))
        .unwrap();
    assert_eq!(refusal(&registry_, start + left / 2, at("10:12:30")), None);
    // The clock moves back, then forward.
    assert_eq!(
        refusal(&registry_, start + left, at("09:00:00")),
        Some(Refusal::Expired)
    );
    assert_eq!(
        refusal(&registry_, start, at("10:15:00")),
        Some(Refusal::Expired)
    );
    assert_eq!(
        registry().apply_at(&sealed(vector()), start, at("10:15:00")),
        Err(SnapshotError::Expired)
    );

    // The control plane is ahead: accepted up to 30 seconds, without extra time.
    let ahead = registry();
    assert_eq!(
        ahead.apply_at(&sealed(vector()), start, at("09:59:29")),
        Err(SnapshotError::FutureDate)
    );
    assert_eq!(
        ahead.apply_at(&sealed(vector()), start, at("09:59:30")),
        Ok(true)
    );
    assert_eq!(
        refusal(&ahead, start, at("10:14:30")),
        Some(Refusal::Expired)
    );
}

#[test]
fn regression_cab3221_first_deadline_of_an_entry_wins() {
    let (start, now) = (Instant::now(), at("10:00:00"));
    let (soon, far) = ("2026-12-28T10:00:12Z", "+99999-01-01T00:00:00Z");
    let limit = Duration::from_secs(12);
    for (expires_at, key_expires_at) in [
        (json!(soon), Value::Null),
        (json!(soon), json!(far)),
        (json!(far), json!(soon)),
        (Value::Null, json!(soon)),
    ] {
        let mut value = vector();
        let entry = &mut value["subscriptions"][0];
        entry["using_previous_key"] = (!key_expires_at.is_null()).into();
        entry["expires_at"] = expires_at;
        entry["key_expires_at"] = key_expires_at;
        let registry = registry();
        registry.apply_at(&sealed(value), start, now).unwrap();
        let before = registry.decide_at(KEY, start, now + Duration::from_secs(11));
        assert!(before.is_ok());
        for (instant, time) in [(start, now + limit), (start + limit, now - limit)] {
            assert_eq!(
                registry.decide_at(KEY, instant, time).unwrap_err(),
                Refusal::NotSubscribed
            );
        }
    }
}
