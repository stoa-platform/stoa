// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

//! Append-only MCP admission records, independent of audit delivery and acknowledgements.

use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::path::PathBuf;
use std::sync::Arc;

use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use chrono::{DateTime, Utc};
use jsonwebtoken::{crypto, Algorithm, EncodingKey};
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
    key: EncodingKey,
    trust: PolicyTrustSet,
}

impl DecisionSigner {
    fn load(config: &Config) -> Result<Option<Self>, &'static str> {
        let (path, kid) = match (
            &config.decisions_signing_key_file,
            &config.decisions_signing_kid,
        ) {
            (None, None) => return Ok(None),
            (Some(path), Some(kid)) => (path, kid),
            _ => return Err("Incomplete decision signing configuration"),
        };
        let trust = config
            .policy_trust_jwks_file
            .as_deref()
            .and_then(|path| PolicyTrustStore::open(path).current())
            .filter(|set| set.key(kid).is_some())
            .ok_or("Decision signing key is not pinned")?;
        let der = fs::read(path).map_err(|_| "Cannot read decision signing key")?;
        let header = DecisionHeader {
            alg: Algorithm::EdDSA,
            typ: DECISION_TYP.into(),
            kid: kid.clone(),
        };
        Ok(Some(Self {
            protected: URL_SAFE_NO_PAD
                .encode(serde_json::to_vec(&header).map_err(|_| "Invalid decision header")?),
            key: EncodingKey::from_ed_der(&der),
            trust,
        }))
    }

    fn signed_line(&self, mut value: Value) -> io::Result<Vec<u8>> {
        let input = signing_input(&self.protected, &value)?;
        let signature = crypto::sign(input.as_bytes(), &self.key, Algorithm::EdDSA)
            .map_err(|_| io::Error::other("Decision signing failed"))?;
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

pub(crate) fn args_sha256(mut args: serde_json::Value) -> io::Result<String> {
    args.sort_all_objects();
    use std::fmt::Write as _;
    let mut hex = String::with_capacity(64);
    for byte in Sha256::digest(serde_json::to_vec(&args)?) {
        write!(hex, "{byte:02x}").expect("writing to a string");
    }
    Ok(hex)
}

pub(crate) struct DecisionJournal {
    dir: PathBuf,
    signer: Result<Option<DecisionSigner>, &'static str>,
    active: Mutex<Option<(PathBuf, u64)>>,
}

impl DecisionJournal {
    pub(crate) fn from_config(config: &Config) -> Option<Arc<Self>> {
        Some(Arc::new(Self {
            dir: config.decisions_dir.clone()?,
            signer: DecisionSigner::load(config),
            active: Mutex::default(),
        }))
    }

    pub(crate) async fn append(self: &Arc<Self>, record: DecisionRecord) -> io::Result<()> {
        let journal = Arc::clone(self);
        tokio::task::spawn_blocking(move || {
            let mut value = serde_json::to_value(record)?;
            value.sort_all_objects();
            let signer = journal
                .signer
                .as_ref()
                .map_err(|msg| io::Error::other(*msg))?;
            let mut line = match signer {
                Some(signer) => signer.signed_line(value)?,
                None => serde_json::to_vec(&value)?,
            };
            line.push(b'\n');
            journal.write_line(&line)
        })
        .await?
    }

    fn write_line(&self, line: &[u8]) -> io::Result<()> {
        const SEGMENT_BYTES: u64 = 16 * 1024 * 1024;
        let mut active = self.active.lock();
        // Each writer starts a new segment on restart or after a failed append.
        // Never concatenate a later record onto a possibly incomplete line.
        let (path, size) = match active.take() {
            Some((path, size)) if size + line.len() as u64 <= SEGMENT_BYTES => (path, size),
            _ => {
                if self.dir.as_os_str().is_empty() {
                    return Err(io::Error::other("Empty decision journal directory"));
                }
                fs::create_dir_all(&self.dir)?;
                (
                    self.dir.join(format!("decisions-{}.seg", Uuid::new_v4())),
                    0,
                )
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
    use aws_lc_rs::signature::{Ed25519KeyPair, KeyPair as _};
    use serde_json::json;

    fn signed_config(root: &std::path::Path) -> (Config, PolicyTrustSet) {
        let der = Ed25519KeyPair::generate_pkcs8(&aws_lc_rs::rand::SystemRandom::new()).unwrap();
        let pair = Ed25519KeyPair::from_pkcs8(der.as_ref()).unwrap();
        let key = root.join("decision.der");
        let pins = root.join("trust.json");
        fs::write(&key, der.as_ref()).unwrap();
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
            policy_trust_jwks_file: Some(pins.to_str().unwrap().into()),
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

    #[tokio::test]
    async fn incomplete_or_mismatched_signing_configuration_never_writes_unsigned_records() {
        let dir = tempfile::tempdir().unwrap();
        let (mut config, _) = signed_config(dir.path());
        let other = tempfile::tempdir().unwrap();
        let (other_config, _) = signed_config(other.path());
        for key in [other_config.decisions_signing_key_file, None] {
            config.decisions_signing_key_file = key;
            let journal = DecisionJournal::from_config(&config).unwrap();
            assert!(journal.append(record(AuditDecision::Allow)).await.is_err());
            assert!(!config.decisions_dir.as_ref().unwrap().exists());
        }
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
        let first = DecisionJournal::from_config(&config).unwrap();
        first.write_line(b"{\"n\":1}\n").unwrap();
        drop(first);
        let second = DecisionJournal::from_config(&config).unwrap();
        second.write_line(b"{\"n\":2}\n").unwrap();
        let spool = crate::audit::AuditSpool::open(crate::audit::SpoolConfig {
            dir: path.clone(),
            capacity_bytes: 4096,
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
            let config = Config::load().unwrap();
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
