//! The private copy on disk.

use super::*;
use std::fs;
use std::os::unix::fs::{symlink, PermissionsExt};
use std::path::Path;

fn saved_in(directory: &Path) -> SubscriptionSnapshotRegistry {
    registry().with_file(directory.join("subscriptions.json"))
}

fn write_private(path: &Path, body: &[u8]) {
    fs::write(path, body).unwrap();
    fs::set_permissions(path, fs::Permissions::from_mode(0o600)).unwrap();
}

fn names(directory: &Path) -> Vec<String> {
    let mut names: Vec<_> = (fs::read_dir(directory).unwrap())
        .map(|entry| entry.unwrap().file_name().into_string().unwrap())
        .collect();
    names.sort();
    names
}

#[test]
fn regression_cab3221_restart_keeps_the_clients_and_the_age() {
    let directory = tempfile::tempdir().unwrap();
    let (start, body) = (Instant::now(), sealed(vector()));
    let first = saved_in(directory.path());
    assert_eq!(first.restore_at(start, at("10:00:00")), Ok(false));
    assert_eq!(first.apply_at(&body, start, at("10:00:00")), Ok(true));
    let path = directory.path().join("subscriptions.json");
    assert_eq!(fs::read(&path).unwrap(), body);
    assert_eq!(
        fs::metadata(&path).unwrap().permissions().mode() & 0o777,
        0o600
    );
    assert_eq!(names(directory.path()), ["subscriptions.json"]);

    // Ten minutes later, without the control plane: five minutes are left.
    let restarted = saved_in(directory.path());
    assert_eq!(restarted.restore_at(start, at("10:10:00")), Ok(true));
    let left = Duration::from_secs(300);
    let before = start + left - Duration::from_secs(1);
    assert!(restarted.decide_at(KEY, before, at("10:14:59")).is_ok());
    let after = restarted.decide_at(KEY, start + left, at("10:14:59"));
    assert_eq!(after.unwrap_err(), Refusal::Expired);
    let older = sealed(generation(6, "10:10:00"));
    assert_eq!(restarted.apply_at(&older, start, at("10:10:00")), Ok(false));
    assert_eq!(fs::read(&path).unwrap(), body);

    let late = saved_in(directory.path());
    assert_eq!(
        late.restore_at(start, at("10:15:00")),
        Err(SnapshotError::Expired)
    );
}

#[test]
fn regression_cab3221_unsafe_or_damaged_file_is_never_restored() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("subscriptions.json");
    let (start, now, body) = (Instant::now(), at("10:00:01"), sealed(vector()));
    let restore = || {
        let registry = saved_in(directory.path());
        let result = registry.restore_at(start, now);
        let loaded = registry.decide_at(KEY, start, now).is_ok();
        assert_eq!(loaded, result == Ok(true));
        result
    };
    write_private(&path, &body);
    assert_eq!(restore(), Ok(true));
    for mode in [0o640, 0o620, 0o604, 0o602, 0o666] {
        fs::set_permissions(&path, fs::Permissions::from_mode(mode)).unwrap();
        assert_eq!(restore(), Err(SnapshotError::UnsafeFile), "{mode:o}");
    }

    let mut other = vector();
    other["gateway_id"] = json!(Uuid::from_u128(0xf2));
    let forged = String::from_utf8(body.clone())
        .unwrap()
        .replace("acme", "evil");
    for (content, error) in [
        (&body[..body.len() / 2], SnapshotError::Malformed),
        (b"", SnapshotError::Malformed),
        (forged.as_bytes(), SnapshotError::HashMismatch),
        (&sealed(other), SnapshotError::WrongGateway),
    ] {
        write_private(&path, content);
        assert_eq!(restore(), Err(error));
    }
    let oversized = fs::OpenOptions::new().write(true).open(&path).unwrap();
    oversized.set_len(MAX_BYTES as u64 + 1).unwrap();
    assert_eq!(restore(), Err(SnapshotError::TooLarge));

    let target = directory.path().join("target.json");
    write_private(&target, &body);
    fs::remove_file(&path).unwrap();
    symlink(&target, &path).unwrap();
    assert_eq!(restore(), Err(SnapshotError::UnsafeFile));
    fs::remove_file(&path).unwrap();
    fs::create_dir(&path).unwrap();
    assert_eq!(restore(), Err(SnapshotError::UnsafeFile));
}

#[test]
fn regression_cab3221_failed_save_still_applies_the_snapshot() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("subscriptions.json");
    let (start, now) = (Instant::now(), at("10:00:01"));
    let registry = saved_in(directory.path());
    let body = sealed(vector());
    registry.apply_at(&body, start, now).unwrap();
    let revoked = |number| {
        let mut value = generation(number, "10:00:00");
        value["subscriptions"] = json!([]);
        sealed(value)
    };

    // No new file can be created here: the client is revoked all the same.
    fs::set_permissions(directory.path(), fs::Permissions::from_mode(0o500)).unwrap();
    let result = registry.apply_at(&revoked(8), start, now);
    fs::set_permissions(directory.path(), fs::Permissions::from_mode(0o700)).unwrap();
    assert_eq!(
        result,
        Err(SnapshotError::NotSaved(ErrorKind::PermissionDenied))
    );
    assert_eq!(
        registry.decide_at(KEY, start, now).unwrap_err(),
        Refusal::NotSubscribed
    );
    assert_eq!(fs::read(&path).unwrap(), body);

    // The temporary file does not survive a failed rename.
    fs::remove_file(&path).unwrap();
    fs::create_dir(&path).unwrap();
    let failed = registry.apply_at(&revoked(9), start, now);
    assert!(matches!(failed, Err(SnapshotError::NotSaved(_))));
    assert_eq!(names(directory.path()), ["subscriptions.json"]);

    // The next snapshot is saved once the disk works.
    fs::remove_dir(&path).unwrap();
    assert_eq!(registry.apply_at(&revoked(10), start, now), Ok(true));
    assert_eq!(fs::read(&path).unwrap(), revoked(10));
}

#[test]
fn regression_cab3221_concurrent_saves_keep_the_latest_generation() {
    let directory = tempfile::tempdir().unwrap();
    let registry = saved_in(directory.path());
    let (start, now) = (Instant::now(), at("10:00:01"));
    std::thread::scope(|scope| {
        for thread in 0..8 {
            let registry = &registry;
            scope.spawn(move || {
                for step in 0..10 {
                    // Each thread publishes its own numbers, up to 80 for the last one.
                    let body = sealed(generation(step * 8 + thread + 1, "10:00:00"));
                    registry.apply_at(&body, start, now).unwrap();
                    assert!(registry.decide_at(KEY, start, now).is_ok());
                }
            });
        }
    });
    let memory = registry.state.load().as_ref().unwrap().generation.get();
    let saved = fs::read(directory.path().join("subscriptions.json")).unwrap();
    let saved: Value = serde_json::from_slice(&saved).unwrap();
    assert_eq!((memory, saved["generation"].as_u64()), (80, Some(80)));
    assert_eq!(names(directory.path()), ["subscriptions.json"]);
}
