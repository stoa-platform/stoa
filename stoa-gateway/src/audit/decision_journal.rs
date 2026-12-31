// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

//! Append-only MCP admission records, independent of audit delivery and acknowledgements.

use std::collections::HashMap;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant};

use aws_lc_rs::signature::{Ed25519KeyPair, KeyPair as _};
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use chrono::{DateTime, Utc};
use jsonwebtoken::{crypto, Algorithm};
use parking_lot::Mutex;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use uuid::Uuid;

use super::AuditDecision;
use crate::config::Config;
use crate::control_plane::policy_trust::{PolicyTrustSet, PolicyTrustStore};

const DECISION_TYP: &str = "stoa-decision+jws";

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct DecisionHeader {
    alg: Algorithm,
    typ: String,
    kid: String,
}

struct DecisionSigner {
    protected: String,
    key: Ed25519KeyPair,
    trust: PolicyTrustSet,
}

impl DecisionSigner {
    fn load(
        config: &Config,
        policy: Option<&PolicyTrustStore>,
    ) -> Result<Option<Self>, &'static str> {
        let (path, kid, pins) = match (
            &config.decisions_signing_key_file,
            &config.decisions_signing_kid,
            &config.decisions_trust_jwks_file,
        ) {
            (None, None, None) => return Ok(None),
            (Some(path), Some(kid), Some(pins)) => (path, kid, pins),
            _ => return Err("Incomplete decision signing configuration"),
        };
        let invalid_trust = "Invalid decision signing trust configuration";
        let pins = fs::canonicalize(pins).map_err(|_| invalid_trust)?;
        let trust = PolicyTrustSet::parse(&fs::read(&pins).map_err(|_| invalid_trust)?)
            .map_err(|_| invalid_trust)?;
        if let Some(policy_path) = &config.policy_trust_jwks_file {
            // Compare against the exact policy snapshot used by both policy verifiers.
            let policies = policy
                .and_then(PolicyTrustStore::current)
                .ok_or(invalid_trust)?;
            if pins == fs::canonicalize(policy_path).map_err(|_| invalid_trust)?
                || trust.overlaps(&policies)
            {
                return Err("Decision and policy trust sets must be separate");
            }
        }
        let public = trust.key(kid).ok_or("Decision signing key is not pinned")?;
        let key = Self::load_private_key(path)?;
        if key.public_key().as_ref() != public.as_bytes() {
            return Err("Invalid decision signing key");
        }
        let header = DecisionHeader {
            alg: Algorithm::EdDSA,
            typ: DECISION_TYP.into(),
            kid: kid.clone(),
        };
        Ok(Some(Self {
            protected: URL_SAFE_NO_PAD
                .encode(serde_json::to_vec(&header).map_err(|_| "Invalid decision header")?),
            key,
            trust,
        }))
    }

    fn load_private_key(path: &std::path::Path) -> Result<Ed25519KeyPair, &'static str> {
        let invalid_key = "Invalid decision signing key";
        let mut options = OpenOptions::new();
        options.read(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            // Do not block on a FIFO before we can check the opened file.
            options.custom_flags(libc::O_NONBLOCK);
        }
        let mut file = options.open(path).map_err(|_| invalid_key)?;
        let meta = file.metadata().map_err(|_| invalid_key)?;
        if !meta.is_file() {
            return Err(invalid_key);
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            if meta.permissions().mode() & 0o077 != 0 {
                return Err(invalid_key);
            }
        }
        let mut der = Vec::new();
        file.read_to_end(&mut der).map_err(|_| invalid_key)?;
        Ed25519KeyPair::from_pkcs8(&der).map_err(|_| invalid_key)
    }

    fn signed_line(&self, mut value: Value) -> io::Result<Vec<u8>> {
        let input = signing_input(&self.protected, &value)?;
        let signature = self
            .key
            .try_sign(input.as_bytes())
            .map_err(|_| io::Error::other("Decision signing failed"))?;
        let signature = URL_SAFE_NO_PAD.encode(signature.as_ref());
        value["signature"] = Value::String(format!("{}..{signature}", self.protected));
        value.sort_all_objects();
        let line = serde_json::to_vec(&value)?;
        verify_decision_record(&line, &self.trust)?;
        Ok(line)
    }
}

fn signing_input(protected: &str, value: &Value) -> io::Result<String> {
    let payload = URL_SAFE_NO_PAD.encode(serde_json::to_vec(value)?);
    Ok(format!("{protected}.{payload}"))
}

/// Verify one sorted, compact JSON journal record against pinned Ed25519 keys.
/// The detached JWS covers every field except `signature`. Unsigned lines fail.
pub fn verify_decision_record(line: &[u8], trust: &PolicyTrustSet) -> io::Result<()> {
    let invalid = || io::Error::new(io::ErrorKind::InvalidData, "Invalid signed decision record");
    let line = line.strip_suffix(b"\n").unwrap_or(line);
    let mut value: Value = serde_json::from_slice(line).map_err(|_| invalid())?;
    value.sort_all_objects();
    // Reject ambiguous input, including duplicate fields collapsed by the JSON parser.
    if serde_json::to_vec(&value)? != line {
        return Err(invalid());
    }
    let signature = value
        .as_object_mut()
        .and_then(|obj| obj.remove("signature"))
        .ok_or_else(invalid)?;
    let (protected, sig) = signature
        .as_str()
        .and_then(|s| s.split_once(".."))
        .ok_or_else(invalid)?;
    let bytes = URL_SAFE_NO_PAD.decode(protected).map_err(|_| invalid())?;
    if bytes.first() != Some(&b'{') {
        return Err(invalid());
    }
    let header: DecisionHeader = serde_json::from_slice(&bytes).map_err(|_| invalid())?;
    if header.alg != Algorithm::EdDSA || header.typ != DECISION_TYP {
        return Err(invalid());
    }
    let key = trust.key(&header.kid).ok_or_else(invalid)?;
    value.sort_all_objects();
    let input = signing_input(protected, &value)?;
    if !crypto::verify(sig, input.as_bytes(), key, Algorithm::EdDSA).unwrap_or(false) {
        return Err(invalid());
    }
    serde_json::from_value::<DecisionRecord>(value)
        .map(|_| ())
        .map_err(|_| invalid())
}

#[derive(Serialize, Deserialize)]
pub(crate) struct DecisionRecord {
    pub schema_version: u8,
    pub decision_id: Uuid,
    pub occurred_at: DateTime<Utc>,
    pub outcome: AuditDecision,
    pub reason: Option<String>,
    pub tenant_id: String,
    pub user: String,
    pub client: String,
    #[serde(default)]
    pub delegation_chain: Vec<String>,
    pub tool: String,
    pub args_sha256: String,
    pub policy_version: Option<u64>,
}

/// Lowercase SHA-256 hex of compact UTF-8 JSON. Sort keys by Unicode code point
/// recursively, including objects in arrays. Use serde_json's parsed number spelling
/// (1 and 1.0 differ). Duplicate keys already collapsed to the last value, as
/// forwarded to the tool. This is not RFC 8785.
pub(crate) fn args_sha256(mut args: serde_json::Value) -> io::Result<String> {
    args.sort_all_objects();
    use std::fmt::Write as _;
    let mut hex = String::with_capacity(64);
    for byte in Sha256::digest(serde_json::to_vec(&args)?) {
        write!(hex, "{byte:02x}").expect("writing to a string");
    }
    Ok(hex)
}

/// Callers choose this text. Keep what fits on one short line of a record.
pub(crate) fn bounded(text: &str) -> String {
    text.chars().filter(|c| !c.is_control()).take(255).collect()
}

/// Records written per minute and per key for requests refused before the tool pipeline.
pub(crate) const REFUSALS_PER_MINUTE: u32 = 60;

/// Such refusals cost the caller nothing, while each record is flushed to disk.
/// The budget bounds how fast they are written, [`REFUSAL_BYTES`] how much they occupy.
#[derive(Default)]
struct RefusalBudget {
    started: Option<Instant>,
    used: HashMap<String, u32>,
}

impl RefusalBudget {
    fn admit(&mut self, key: &str, now: Instant) -> bool {
        if self
            .started
            .is_none_or(|started| now.duration_since(started) >= Duration::from_secs(60))
        {
            self.started = Some(now);
            self.used.clear();
        }
        let used = self.used.entry(key.to_owned()).or_default();
        *used = used.saturating_add(1);
        *used <= REFUSALS_PER_MINUTE
    }
}

const SEGMENT_BYTES: u64 = 16 * 1024 * 1024;

/// Disk space for these refusals. They have their own segments, so the cap holds across
/// restarts, never counts or delays admitted calls, and lifts when segments are archived.
pub(crate) const REFUSAL_BYTES: u64 = 256 * 1024 * 1024;
const REFUSED_PREFIX: &str = "decisions-refused-";

/// Path and size of the segment being written.
type ActiveSegment = Mutex<Option<(PathBuf, u64)>>;

pub(crate) struct DecisionJournal {
    dir: PathBuf,
    signer: Option<DecisionSigner>,
    refusals: Mutex<RefusalBudget>,
    active: ActiveSegment,
    active_refused: ActiveSegment,
}

impl DecisionJournal {
    pub(crate) fn from_config(
        config: &Config,
        policy: Option<&PolicyTrustStore>,
    ) -> Result<Option<Arc<Self>>, &'static str> {
        let signer = DecisionSigner::load(config, policy)?;
        if signer.is_some()
            && config
                .decisions_dir
                .as_deref()
                .is_none_or(|dir| dir.as_os_str().is_empty())
        {
            return Err("Decision signing requires a journal directory");
        }
        let Some(dir) = &config.decisions_dir else {
            return Ok(None);
        };
        Ok(Some(Arc::new(Self {
            dir: dir.clone(),
            signer,
            refusals: Mutex::default(),
            active: Mutex::default(),
            active_refused: Mutex::default(),
        })))
    }

    /// Whether a refusal charged to `key` may still be written this minute.
    pub(crate) fn admit_refusal(&self, key: &str) -> bool {
        self.refusals.lock().admit(key, Instant::now())
    }

    pub(crate) async fn append(self: &Arc<Self>, record: DecisionRecord) -> io::Result<()> {
        self.store(record, false).await
    }

    /// Store a refusal made before the tool pipeline, within [`REFUSAL_BYTES`].
    pub(crate) async fn append_refusal(self: &Arc<Self>, record: DecisionRecord) -> io::Result<()> {
        self.store(record, true).await
    }

    async fn store(self: &Arc<Self>, record: DecisionRecord, refused: bool) -> io::Result<()> {
        let journal = Arc::clone(self);
        tokio::task::spawn_blocking(move || {
            let mut value = serde_json::to_value(record)?;
            value.sort_all_objects();
            let mut line = match &journal.signer {
                Some(signer) => signer.signed_line(value)?,
                None => serde_json::to_vec(&value)?,
            };
            line.push(b'\n');
            journal.write_line(&line, refused)
        })
        .await?
    }

    /// Fail unless a whole new segment of refusals fits under the cap.
    fn check_refusal_space(&self) -> io::Result<()> {
        let mut used = SEGMENT_BYTES;
        for entry in fs::read_dir(&self.dir)? {
            let entry = entry?;
            let name = entry.file_name();
            if name.to_string_lossy().starts_with(REFUSED_PREFIX) {
                // Failed writes can leave empty files. Counting a block bounds them too.
                used = used.saturating_add(entry.metadata()?.len().max(4096));
            }
        }
        if used > REFUSAL_BYTES {
            return Err(io::Error::new(
                io::ErrorKind::QuotaExceeded,
                "Refusal records reached their disk cap; archive decisions-refused-*.seg",
            ));
        }
        Ok(())
    }

    fn write_line(&self, line: &[u8], refused: bool) -> io::Result<()> {
        let (active, prefix) = if refused {
            (&self.active_refused, REFUSED_PREFIX)
        } else {
            (&self.active, "decisions-")
        };
        let mut active = active.lock();
        // Each writer starts a new segment on restart or after a failed append.
        // Never concatenate a later record onto a possibly incomplete line.
        let (path, size) = match active.take() {
            Some((path, size)) if size + line.len() as u64 <= SEGMENT_BYTES => (path, size),
            _ => {
                if self.dir.as_os_str().is_empty() {
                    return Err(io::Error::other("Empty decision journal directory"));
                }
                fs::create_dir_all(&self.dir)?;
                if refused {
                    self.check_refusal_space()?;
                }
                (self.dir.join(format!("{prefix}{}.seg", Uuid::new_v4())), 0)
            }
        };
        let mut file = OpenOptions::new().create(true).append(true).open(&path)?;
        file.write_all(line)?;
        file.sync_all()?;
        if size == 0 {
            File::open(&self.dir)?.sync_all()?;
        }
        *active = Some((path, size + line.len() as u64));
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::control_plane::policy_artifact::POLICY_ARTIFACT_TYP;
    use crate::control_plane::role_policy::ROLE_POLICY_ARTIFACT_TYP;
    use jsonwebtoken::EncodingKey;
    use serde_json::json;
    #[cfg(unix)]
    use std::os::unix::fs::PermissionsExt;

    fn signed_config(root: &std::path::Path) -> (Config, PolicyTrustSet) {
        let der = Ed25519KeyPair::generate_pkcs8(&aws_lc_rs::rand::SystemRandom::new()).unwrap();
        let pair = Ed25519KeyPair::from_pkcs8(der.as_ref()).unwrap();
        let key = root.join("decision.der");
        let pins = root.join("trust.json");
        fs::write(&key, der.as_ref()).unwrap();
        #[cfg(unix)]
        fs::set_permissions(&key, fs::Permissions::from_mode(0o600)).unwrap();
        let jwks = json!({"keys": [{
            "kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "kid": "decision-1",
            "x": URL_SAFE_NO_PAD.encode(pair.public_key().as_ref())
        }]});
        let bytes = serde_json::to_vec(&jwks).unwrap();
        fs::write(&pins, &bytes).unwrap();
        let config = Config {
            decisions_dir: Some(root.join("records")),
            decisions_signing_key_file: Some(key),
            decisions_signing_kid: Some("decision-1".into()),
            decisions_trust_jwks_file: Some(pins.to_str().unwrap().into()),
            ..Config::default()
        };
        (config, PolicyTrustSet::parse(&bytes).unwrap())
    }

    fn record(outcome: AuditDecision) -> DecisionRecord {
        DecisionRecord {
            schema_version: 1,
            decision_id: Uuid::new_v4(),
            occurred_at: Utc::now(),
            reason: (outcome == AuditDecision::Deny).then(|| "permission_absent".into()),
            outcome,
            tenant_id: "tenant-a".into(),
            user: "user".into(),
            client: "client".into(),
            delegation_chain: vec!["agent".into()],
            tool: "echo".into(),
            args_sha256: args_sha256(json!({"n": 1})).unwrap(),
            policy_version: Some(3),
        }
    }

    #[test]
    fn regression_refusal_records_are_bounded_per_key_and_minute() {
        let mut budget = RefusalBudget::default();
        let start = Instant::now();
        for _ in 0..REFUSALS_PER_MINUTE {
            assert!(budget.admit("anonymous", start));
        }
        assert!(!budget.admit("anonymous", start));
        assert!(budget.admit("user", start), "one key cannot starve another");
        let next_window = start + Duration::from_secs(60);
        assert!(budget.admit("anonymous", next_window));
        assert_eq!(budget.used.len(), 1, "idle keys do not accumulate");
        assert_eq!(
            bounded(&format!("a\n\u{0}{}", "é".repeat(400)))
                .chars()
                .count(),
            255
        );
    }

    #[test]
    fn regression_refusal_records_stop_at_a_disk_cap_without_affecting_admitted_calls() {
        let dir = tempfile::tempdir().unwrap();
        let config = Config {
            decisions_dir: Some(dir.path().into()),
            ..Config::default()
        };
        // Each restart counts what earlier runs left in the directory.
        let restart = || {
            DecisionJournal::from_config(&config, None)
                .unwrap()
                .unwrap()
        };
        // Admitted calls never use the space reserved for refusals.
        let admitted = File::create(dir.path().join("decisions-old.seg")).unwrap();
        admitted.set_len(REFUSAL_BYTES).unwrap();
        let old = dir.path().join(format!("{REFUSED_PREFIX}old.seg"));
        let earlier = File::create(&old).unwrap();

        earlier.set_len(REFUSAL_BYTES - SEGMENT_BYTES).unwrap();
        let journal = restart();
        journal.write_line(b"{}\n", true).unwrap();
        // The segment opened above fits under the cap even when full. The next does not.
        journal.active_refused.lock().as_mut().unwrap().1 = SEGMENT_BYTES;
        for journal in [journal, restart()] {
            let error = journal.write_line(b"{}\n", true).unwrap_err();
            assert_eq!(error.kind(), io::ErrorKind::QuotaExceeded);
            journal.write_line(b"{}\n", false).unwrap();
            fs::rename(&old, dir.path().join("archived")).unwrap();
            journal.write_line(b"{}\n", true).unwrap();
            fs::rename(dir.path().join("archived"), &old).unwrap();
        }
    }

    #[tokio::test]
    async fn stored_allow_and_deny_verify_only_with_the_pinned_key_and_original_payload() {
        let dir = tempfile::tempdir().unwrap();
        let (config, trust) = signed_config(dir.path());
        let records = config.decisions_dir.clone().unwrap();
        let journal = crate::state::AppState::new(config)
            .decision_journal
            .unwrap();
        for outcome in [AuditDecision::Allow, AuditDecision::Deny] {
            journal.append(record(outcome)).await.unwrap();
        }
        let segment = fs::read_dir(records)
            .unwrap()
            .next()
            .unwrap()
            .unwrap()
            .path();
        let text = fs::read_to_string(segment).unwrap();
        let other = tempfile::tempdir().unwrap();
        let (_, wrong_key) = signed_config(other.path());
        assert_eq!(text.lines().count(), 2);
        for line in text.lines() {
            verify_decision_record(line.as_bytes(), &trust).unwrap();
            assert!(verify_decision_record(line.as_bytes(), &wrong_key).is_err());
            let duplicate = line.replacen('{', r#"{"outcome":"deny","#, 1);
            assert!(verify_decision_record(duplicate.as_bytes(), &trust).is_err());
            assert!(verify_decision_record(&line.as_bytes()[..line.len() - 1], &trust).is_err());
            let mut value: Value = serde_json::from_str(line).unwrap();
            value["outcome"] = if value["outcome"] == "allow" {
                json!("deny")
            } else {
                json!("allow")
            };
            assert!(verify_decision_record(&serde_json::to_vec(&value).unwrap(), &trust).is_err());
            value.as_object_mut().unwrap().remove("signature");
            assert!(verify_decision_record(&serde_json::to_vec(&value).unwrap(), &trust).is_err());
        }
    }

    fn assert_startup_rejected(config: &Config, expected: &str) {
        let monitor = crate::memory::MemoryMonitor::for_runtime(config);
        let err = crate::state::AppState::try_with_memory_monitor(config.clone(), monitor)
            .err()
            .expect("invalid signing configuration must stop startup");
        assert_eq!(err, expected);
        assert!(!config.decisions_dir.as_ref().is_some_and(|p| p.exists()));
    }

    #[test]
    fn regression_invalid_signer_fails_before_first_append() {
        let dir = tempfile::tempdir().unwrap();
        let (mut config, _) = signed_config(dir.path());
        let other = tempfile::tempdir().unwrap();
        let (other_config, _) = signed_config(other.path());
        let records = config.decisions_dir.take();
        assert_startup_rejected(&config, "Decision signing requires a journal directory");
        config.decisions_dir = records;
        let key = config.decisions_signing_key_file.take().unwrap();
        assert_startup_rejected(&config, "Incomplete decision signing configuration");
        config.decisions_signing_key_file = other_config.decisions_signing_key_file;
        assert_startup_rejected(&config, "Invalid decision signing key");
        fs::write(&key, b"invalid DER").unwrap();
        config.decisions_signing_key_file = Some(key);
        assert_startup_rejected(&config, "Invalid decision signing key");
    }

    #[test]
    fn regression_policy_jwks_cannot_replace_or_overlap_decision_trust() {
        let dir = tempfile::tempdir().unwrap();
        let (mut config, _) = signed_config(dir.path());
        let overlap = "Decision and policy trust sets must be separate";
        config.policy_trust_jwks_file = config.decisions_trust_jwks_file.take();
        assert_startup_rejected(&config, "Incomplete decision signing configuration");
        config.decisions_trust_jwks_file = config.policy_trust_jwks_file.clone();
        assert_startup_rejected(&config, overlap);

        let other = tempfile::tempdir().unwrap();
        let (other_config, _) = signed_config(other.path());
        config.policy_trust_jwks_file = other_config.decisions_trust_jwks_file;
        assert_startup_rejected(&config, overlap); // Same kid, different keys and files.
        let policy = config.policy_trust_jwks_file.as_ref().unwrap();
        let distinct = fs::read_to_string(policy)
            .unwrap()
            .replace("decision-1", "policy-1");
        fs::write(policy, distinct).unwrap();
        assert!(crate::state::AppState::new(config.clone())
            .decision_journal
            .is_some());

        fs::write(policy, b"invalid").unwrap();
        assert_startup_rejected(&config, "Invalid decision signing trust configuration");
        let reused = fs::read_to_string(config.decisions_trust_jwks_file.as_ref().unwrap())
            .unwrap()
            .replace("decision-1", "policy-1");
        fs::write(policy, reused).unwrap();
        assert_startup_rejected(&config, overlap);
    }

    #[test]
    fn regression_signing_key_must_be_a_private_regular_file() {
        let dir = tempfile::tempdir().unwrap();
        let (mut config, _) = signed_config(dir.path());
        #[cfg(unix)]
        for mode in [0o644, 0o610, 0o602] {
            let key = config.decisions_signing_key_file.as_ref().unwrap();
            fs::set_permissions(key, fs::Permissions::from_mode(mode)).unwrap();
            assert_startup_rejected(&config, "Invalid decision signing key");
        }
        config.decisions_signing_key_file = Some(dir.path().to_owned());
        assert_startup_rejected(&config, "Invalid decision signing key");
    }

    #[test]
    fn signatures_for_policy_types_do_not_authorize_decision_records() {
        let dir = tempfile::tempdir().unwrap();
        let (config, trust) = signed_config(dir.path());
        let key = EncodingKey::from_ed_der(
            &fs::read(config.decisions_signing_key_file.unwrap()).unwrap(),
        );
        let mut value = serde_json::to_value(record(AuditDecision::Allow)).unwrap();
        value.sort_all_objects();
        let mut header = jsonwebtoken::Header::new(Algorithm::EdDSA);
        header.kid = config.decisions_signing_kid;
        for typ in [DECISION_TYP, POLICY_ARTIFACT_TYP, ROLE_POLICY_ARTIFACT_TYP] {
            header.typ = Some(typ.into());
            let jws = jsonwebtoken::encode(&header, &value, &key).unwrap();
            let parts: Vec<_> = jws.split('.').collect();
            let mut line = value.clone();
            line["signature"] = json!(format!("{}..{}", parts[0], parts[2]));
            line.sort_all_objects();
            let result = verify_decision_record(&serde_json::to_vec(&line).unwrap(), &trust);
            assert_eq!(result.is_ok(), typ == DECISION_TYP);
        }
    }

    #[test]
    fn decision_journal_survives_restart_and_audit_spool_recovery() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().to_path_buf();
        let config = Config {
            decisions_dir: Some(path.clone()),
            ..Config::default()
        };
        let first = DecisionJournal::from_config(&config, None)
            .unwrap()
            .unwrap();
        first.write_line(b"{\"n\":1}\n", false).unwrap();
        drop(first);
        let second = DecisionJournal::from_config(&config, None)
            .unwrap()
            .unwrap();
        second.write_line(b"{\"n\":2}\n", true).unwrap();
        let spool = crate::audit::AuditSpool::open(crate::audit::SpoolConfig {
            dir: path.clone(),
            capacity_bytes: 4096,
            tenant_capacity_bytes: 4096,
            segment_bytes: 4096,
            high_water_pct: 80,
        })
        .unwrap();
        assert_eq!(spool.depth(), 0);
        let mut segments: Vec<_> = fs::read_dir(path)
            .unwrap()
            .map(|entry| fs::read_to_string(entry.unwrap().path()).unwrap())
            .collect();
        segments.sort();
        assert_eq!(segments, ["{\"n\":1}\n", "{\"n\":2}\n"]);
    }

    #[test]
    #[expect(
        clippy::result_large_err,
        reason = "Figment Jail requires its own error type"
    )]
    fn decision_journal_is_opt_in() {
        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            assert!(crate::config::Config::load()
                .unwrap()
                .decisions_dir
                .is_none());
            jail.set_env("STOA_DECISIONS_DIR", "/var/lib/decisions");
            jail.set_env("STOA_DECISIONS_SIGNING_KEY_FILE", "/keys/decision.der");
            jail.set_env("STOA_DECISIONS_SIGNING_KID", "decision-1");
            jail.set_env("STOA_DECISIONS_TRUST_JWKS_FILE", "/keys/decisions.json");
            let config = Config::load().unwrap();
            assert_eq!(
                config.decisions_trust_jwks_file.as_deref(),
                Some("/keys/decisions.json")
            );
            assert!(config.policy_trust_jwks_file.is_none());
            assert_eq!(config.decisions_signing_kid.as_deref(), Some("decision-1"));
            assert_eq!(
                config.decisions_signing_key_file,
                Some(PathBuf::from("/keys/decision.der"))
            );
            assert_eq!(
                config.decisions_dir,
                Some(PathBuf::from("/var/lib/decisions"))
            );
            Ok(())
        });
    }
}
