// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

//! Append-only MCP admission records, independent of audit delivery and acknowledgements.

use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::path::PathBuf;
use std::sync::Arc;

use chrono::{DateTime, Utc};
use parking_lot::Mutex;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use uuid::Uuid;

use super::AuditDecision;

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
    active: Mutex<Option<(PathBuf, u64)>>,
}

impl DecisionJournal {
    pub(crate) fn new(dir: PathBuf) -> Arc<Self> {
        Arc::new(Self {
            dir,
            active: Mutex::default(),
        })
    }

    pub(crate) async fn append(self: &Arc<Self>, record: DecisionRecord) -> io::Result<()> {
        let journal = Arc::clone(self);
        tokio::task::spawn_blocking(move || {
            let mut value = serde_json::to_value(record)?;
            value.sort_all_objects();
            let mut line = serde_json::to_vec(&value)?;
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

    #[test]
    fn decision_journal_survives_restart_and_audit_spool_recovery() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().to_path_buf();
        let first = DecisionJournal::new(path.clone());
        first.write_line(b"{\"n\":1}\n").unwrap();
        drop(first);
        let second = DecisionJournal::new(path.clone());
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
            assert_eq!(
                crate::config::Config::load().unwrap().decisions_dir,
                Some(PathBuf::from("/var/lib/decisions"))
            );
            Ok(())
        });
    }
}
