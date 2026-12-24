use std::{
    collections::{BTreeMap, HashMap},
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    path::{Path, PathBuf},
    time::Duration,
};

use chrono::Utc;
use parking_lot::Mutex;
use serde::{Deserialize, Serialize};
use thiserror::Error;
use uuid::Uuid;

use super::AuditEvent;

const SEGMENT_EXT: &str = "seg";

#[derive(Clone, Debug)]
pub struct SpoolConfig {
    pub dir: PathBuf,
    pub capacity_bytes: u64,
    /// Bytes one tenant may hold, so that it cannot use up the spool for the others.
    pub tenant_capacity_bytes: u64,
    pub segment_bytes: u64,
    pub high_water_pct: u8,
}

#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub struct SpoolCursor {
    pub segment_id: u64,
    pub offset: usize,
}

#[derive(Debug, Error)]
pub enum SpoolError {
    #[error("audit spool gap declared: {0}")]
    GapDeclared(String),
}

pub struct AuditSpool {
    config: SpoolConfig,
    state: Mutex<SpoolState>,
}

#[derive(Default)]
struct SpoolState {
    records: Vec<StoredRecord>,
    segments: BTreeMap<u64, SegmentState>,
    tenant_bytes: HashMap<Uuid, u64>,
    // Keep the highest assigned ID even after compaction so stale cursors stay invalid.
    last_segment_id: u64,
    bytes_on_disk: u64,
    /// Segment that a failed append may have left with a partial line, and its size before.
    torn_segment: Option<(u64, u64)>,
}

struct StoredRecord {
    cursor: SpoolCursor,
    event: AuditEvent,
    bytes: u64,
    acked: bool,
}

#[derive(Default)]
struct SegmentState {
    bytes: u64,
    event_count: usize,
    acked_count: usize,
}

#[derive(Serialize, Deserialize)]
struct WalRecord {
    idempotency_key: Uuid,
    #[serde(flatten)]
    event: AuditEvent,
}

impl AuditSpool {
    pub fn open(config: SpoolConfig) -> Result<Self, SpoolError> {
        fs::create_dir_all(&config.dir)
            .map_err(|err| SpoolError::GapDeclared(format!("create spool dir: {err}")))?;
        let state = recover(&config.dir)?;
        Ok(Self {
            config,
            state: Mutex::new(state),
        })
    }

    pub fn append(&self, mut event: AuditEvent) -> Result<(), SpoolError> {
        event.idempotency_key = Uuid::new_v4();
        let record = WalRecord {
            idempotency_key: event.idempotency_key,
            event: event.clone(),
        };
        let mut line = serde_json::to_vec(&record)
            .map_err(|err| SpoolError::GapDeclared(format!("serialize audit event: {err}")))?;
        line.push(b'\n');
        let line_len = line.len() as u64;

        let mut state = self.state.lock();
        restore_torn_segment(&self.config.dir, &mut state)?;
        if state.bytes_on_disk.saturating_add(line_len) > self.config.capacity_bytes {
            return Err(SpoolError::GapDeclared(
                "audit spool capacity exhausted".into(),
            ));
        }
        let tenant_id = event.tenant_id;
        let tenant_bytes = state.tenant_bytes.get(&tenant_id).copied().unwrap_or(0);
        if tenant_bytes.saturating_add(line_len) > self.config.tenant_capacity_bytes {
            return Err(SpoolError::GapDeclared(format!(
                "audit spool share of tenant {tenant_id} exhausted"
            )));
        }
        let mut segment_id = state.last_segment_id;
        if state.segments.get(&segment_id).is_none_or(|segment| {
            segment.bytes > 0 && segment.bytes.saturating_add(line_len) > self.config.segment_bytes
        }) {
            segment_id = segment_id.checked_add(1).ok_or_else(|| {
                SpoolError::GapDeclared("audit spool segment IDs exhausted".into())
            })?;
        }
        let path = segment_path(&self.config.dir, segment_id);
        let mut file = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&path)
            .map_err(|err| SpoolError::GapDeclared(format!("open segment: {err}")))?;
        let intact_bytes = file
            .metadata()
            .map_err(|err| SpoolError::GapDeclared(format!("read segment size: {err}")))?
            .len();
        if let Err(err) = file.write_all(&line).and_then(|()| file.sync_all()) {
            state.torn_segment = Some((segment_id, intact_bytes));
            let mut gap = format!("durable append failed: {err}");
            if let Err(err) = restore_torn_segment(&self.config.dir, &mut state) {
                gap = format!("{gap}; {err}");
            }
            return Err(SpoolError::GapDeclared(gap));
        }

        state.last_segment_id = segment_id;
        let segment = state.segments.entry(segment_id).or_default();
        let cursor = SpoolCursor {
            segment_id,
            offset: segment.event_count,
        };
        segment.bytes = segment.bytes.saturating_add(line_len);
        segment.event_count += 1;
        state.bytes_on_disk = state.bytes_on_disk.saturating_add(line_len);
        *state.tenant_bytes.entry(tenant_id).or_default() += line_len;
        state.records.push(StoredRecord {
            cursor,
            event,
            bytes: line_len,
            acked: false,
        });
        Ok(())
    }

    pub fn drain_oldest(&self, max: usize) -> Vec<(SpoolCursor, AuditEvent)> {
        self.state
            .lock()
            .records
            .iter()
            .filter(|record| !record.acked)
            .take(max)
            .map(|record| (record.cursor, record.event.clone()))
            .collect()
    }

    pub fn ack(&self, cursor: SpoolCursor) -> Result<(), SpoolError> {
        let mut state = self.state.lock();
        if let Some(record) = state
            .records
            .iter_mut()
            .find(|record| record.cursor == cursor)
        {
            if !record.acked {
                record.acked = true;
                if let Some(segment) = state.segments.get_mut(&cursor.segment_id) {
                    segment.acked_count += 1;
                }
            }
        }
        compact_acked_segments(&self.config.dir, &mut state)
    }

    pub fn depth(&self) -> usize {
        self.state
            .lock()
            .records
            .iter()
            .filter(|record| !record.acked)
            .count()
    }

    pub fn oldest_age(&self) -> Option<Duration> {
        self.state
            .lock()
            .records
            .iter()
            .filter(|record| !record.acked)
            .map(|record| Utc::now().signed_duration_since(record.event.occurred_at))
            .filter_map(|age| age.to_std().ok())
            .max()
    }

    pub fn is_over_high_water(&self) -> bool {
        let state = self.state.lock();
        state.bytes_on_disk.saturating_mul(100)
            >= self
                .config
                .capacity_bytes
                .saturating_mul(self.config.high_water_pct as u64)
    }
}

fn recover(dir: &Path) -> Result<SpoolState, SpoolError> {
    let mut state = SpoolState::default();
    let mut segments = fs::read_dir(dir)
        .map_err(|err| SpoolError::GapDeclared(format!("read spool dir: {err}")))?
        .filter_map(Result::ok)
        .filter_map(|entry| segment_id(entry.path()).map(|id| (id, entry.path())))
        .collect::<Vec<_>>();
    segments.sort_by_key(|(id, _)| *id);
    let last_segment = segments.last().map(|(id, _)| *id);

    for (id, path) in segments {
        let is_last = Some(id) == last_segment;
        let records = recover_segment(id, &path, is_last)?;
        let segment = state.segments.entry(id).or_default();
        for (event, bytes) in records {
            let cursor = SpoolCursor {
                segment_id: id,
                offset: segment.event_count,
            };
            segment.event_count += 1;
            segment.bytes = segment.bytes.saturating_add(bytes);
            state.bytes_on_disk = state.bytes_on_disk.saturating_add(bytes);
            *state.tenant_bytes.entry(event.tenant_id).or_default() += bytes;
            state.records.push(StoredRecord {
                cursor,
                event,
                bytes,
                acked: false,
            });
        }
        state.last_segment_id = id;
    }
    Ok(state)
}

fn recover_segment(
    segment_id: u64,
    path: &Path,
    is_last: bool,
) -> Result<Vec<(AuditEvent, u64)>, SpoolError> {
    let mut data = Vec::new();
    File::open(path)
        .and_then(|mut file| file.read_to_end(&mut data))
        .map_err(|err| SpoolError::GapDeclared(format!("read segment: {err}")))?;
    if !data.ends_with(b"\n") {
        if !is_last {
            return Err(SpoolError::GapDeclared(format!(
                "segment {segment_id} has non-trailing partial record"
            )));
        }
        let truncate_at = data
            .iter()
            .rposition(|byte| *byte == b'\n')
            .map_or(0, |pos| pos + 1);
        File::options()
            .write(true)
            .open(path)
            .and_then(|file| file.set_len(truncate_at as u64))
            .map_err(|err| SpoolError::GapDeclared(format!("truncate partial record: {err}")))?;
        data.truncate(truncate_at);
    }

    let mut records = Vec::new();
    let mut start = 0;
    for (idx, byte) in data.iter().enumerate() {
        if *byte != b'\n' {
            continue;
        }
        let line = &data[start..idx];
        let bytes = (idx + 1 - start) as u64;
        start = idx + 1;
        if line.is_empty() {
            continue;
        }
        let mut record: WalRecord = serde_json::from_slice(line).map_err(|err| {
            SpoolError::GapDeclared(format!("corrupt segment {segment_id}: {err}"))
        })?;
        record.event.idempotency_key = record.idempotency_key;
        records.push((record.event, bytes));
    }
    Ok(records)
}

/// Cut a segment back to its size before a failed append. No event is accepted until this
/// succeeds, so the segment stays the last one, where `recover` removes a partial line.
fn restore_torn_segment(dir: &Path, state: &mut SpoolState) -> Result<(), SpoolError> {
    let Some((segment_id, intact_bytes)) = state.torn_segment else {
        return Ok(());
    };
    File::options()
        .write(true)
        .open(segment_path(dir, segment_id))
        .and_then(|file| file.set_len(intact_bytes).and_then(|()| file.sync_all()))
        .map_err(|err| SpoolError::GapDeclared(format!("restore segment {segment_id}: {err}")))?;
    state.torn_segment = None;
    Ok(())
}

fn compact_acked_segments(dir: &Path, state: &mut SpoolState) -> Result<(), SpoolError> {
    let removable = state
        .segments
        .iter()
        .filter(|(_, segment)| {
            segment.event_count > 0 && segment.acked_count == segment.event_count
        })
        .map(|(id, _)| *id)
        .collect::<Vec<_>>();
    for segment_id in removable {
        fs::remove_file(segment_path(dir, segment_id))
            .map_err(|err| SpoolError::GapDeclared(format!("remove acked segment: {err}")))?;
        state.segments.remove(&segment_id);
        state.torn_segment.take_if(|(id, _)| *id == segment_id);
        let SpoolState {
            records,
            tenant_bytes,
            bytes_on_disk,
            ..
        } = state;
        records.retain(|record| {
            if record.cursor.segment_id != segment_id {
                return true;
            }
            *bytes_on_disk = bytes_on_disk.saturating_sub(record.bytes);
            if let Some(bytes) = tenant_bytes.get_mut(&record.event.tenant_id) {
                *bytes = bytes.saturating_sub(record.bytes);
            }
            false
        });
        tenant_bytes.retain(|_, bytes| *bytes > 0);
    }
    Ok(())
}

fn segment_path(dir: &Path, id: u64) -> PathBuf {
    dir.join(format!("{id:08}.{SEGMENT_EXT}"))
}

fn segment_id(path: PathBuf) -> Option<u64> {
    (path.extension()?.to_str()? == SEGMENT_EXT)
        .then(|| path.file_stem()?.to_str()?.parse().ok())
        .flatten()
}

#[cfg(test)]
mod tests {
    use std::collections::BTreeSet;

    use chrono::TimeZone;
    use serde_json::json;
    use tempfile::tempdir;

    use super::*;
    use crate::audit::AuditDecision;

    fn config(dir: PathBuf) -> SpoolConfig {
        SpoolConfig {
            dir,
            capacity_bytes: 4096,
            tenant_capacity_bytes: 4096,
            segment_bytes: 4096,
            high_water_pct: 80,
        }
    }

    fn event(i: u128) -> AuditEvent {
        AuditEvent {
            idempotency_key: Uuid::nil(),
            source: "stoa-gateway".into(),
            event_type: "TOOL_CALL_DECISION".into(),
            decision: AuditDecision::Deny,
            reason: format!("reason-{i}"),
            tenant_id: Uuid::from_u128(1),
            actor_id: Some(Uuid::from_u128(2)),
            session_id: Some("sid".into()),
            resource_type: "mcp_tool".into(),
            resource_id: format!("tool-{i}"),
            tool_call_id: Uuid::from_u128(3 + i),
            approval_id: None,
            policy_version: Some("policy-v1".into()),
            correlation_id: Uuid::from_u128(99 + i),
            occurred_at: Utc.timestamp_opt(1_700_000_000 + i as i64, 0).unwrap(),
            details: json!({ "n": i }),
        }
    }

    #[test]
    fn regression_audit_spool_survives_process_restart() {
        // regression for CAB-2227
        let dir = tempdir().unwrap();
        let spool = AuditSpool::open(config(dir.path().into())).unwrap();
        spool.append(event(1)).unwrap();
        spool.append(event(2)).unwrap();
        let idempotency_key = spool.drain_oldest(1)[0].1.idempotency_key;
        drop(spool);

        let recovered = AuditSpool::open(config(dir.path().into())).unwrap();
        let drained = recovered.drain_oldest(10);
        assert_eq!(drained.len(), 2);
        assert_eq!(drained[0].1.resource_id, "tool-1");
        assert_eq!(drained[1].1.resource_id, "tool-2");
        assert_eq!(drained[0].1.idempotency_key, idempotency_key);
        assert!(!drained[0].1.idempotency_key.is_nil());
    }

    #[test]
    fn regression_audit_spool_drain_is_oldest_first() {
        // regression for CAB-2227
        let dir = tempdir().unwrap();
        let spool = AuditSpool::open(config(dir.path().into())).unwrap();
        for i in 1..=3 {
            spool.append(event(i)).unwrap();
        }
        let ids = spool
            .drain_oldest(3)
            .into_iter()
            .map(|(_, event)| event.resource_id)
            .collect::<Vec<_>>();
        assert_eq!(ids, ["tool-1", "tool-2", "tool-3"]);
    }

    #[test]
    fn regression_audit_spool_segment_removed_only_after_all_acked() {
        // regression for CAB-2227
        let dir = tempdir().unwrap();
        let spool = AuditSpool::open(config(dir.path().into())).unwrap();
        spool.append(event(1)).unwrap();
        spool.append(event(2)).unwrap();
        let drained = spool.drain_oldest(2);
        spool.ack(drained[0].0).unwrap();
        assert!(segment_path(dir.path(), 1).exists());
        spool.ack(drained[1].0).unwrap();
        assert!(!segment_path(dir.path(), 1).exists());
    }

    #[test]
    fn regression_cab3177_audit_spool_stale_ack_does_not_remove_new_event() {
        let dir = tempdir().unwrap();
        let spool = AuditSpool::open(config(dir.path().into())).unwrap();
        spool.append(event(1)).unwrap();
        let cursor_a = spool.drain_oldest(1)[0].0;
        assert_eq!(cursor_a.segment_id, 1);
        spool.ack(cursor_a).unwrap();
        assert!(!segment_path(dir.path(), 1).exists());

        spool.append(event(2)).unwrap();
        spool.ack(cursor_a).unwrap();

        assert_eq!(spool.depth(), 1);
        let drained = spool.drain_oldest(1);
        assert!(drained[0].0.segment_id > cursor_a.segment_id);
        assert_eq!(drained[0].1.resource_id, "tool-2");
    }

    #[test]
    fn regression_cab3177_compacting_recovered_active_segment_keeps_ids_increasing() {
        let dir = tempdir().unwrap();
        let mut cfg = config(dir.path().into());
        cfg.segment_bytes = 1;
        let spool = AuditSpool::open(cfg.clone()).unwrap();
        spool.append(event(1)).unwrap();
        spool.append(event(2)).unwrap();
        drop(spool);

        let recovered = AuditSpool::open(cfg).unwrap();
        let latest = recovered.drain_oldest(2)[1].0;
        recovered.ack(latest).unwrap();
        recovered.append(event(3)).unwrap();
        assert!(recovered.drain_oldest(2)[1].0.segment_id > latest.segment_id);
    }

    #[test]
    fn regression_audit_spool_reports_over_high_water_at_threshold() {
        // regression for CAB-2227
        let dir = tempdir().unwrap();
        let spool = AuditSpool::open(SpoolConfig {
            capacity_bytes: 700,
            high_water_pct: 50,
            ..config(dir.path().into())
        })
        .unwrap();
        spool.append(event(1)).unwrap();
        assert!(spool.is_over_high_water());
    }

    #[test]
    fn regression_audit_spool_append_fails_loud_when_capacity_exhausted() {
        // regression for CAB-2227
        let dir = tempdir().unwrap();
        let spool = AuditSpool::open(SpoolConfig {
            capacity_bytes: 64,
            ..config(dir.path().into())
        })
        .unwrap();
        assert!(matches!(
            spool.append(event(1)),
            Err(SpoolError::GapDeclared(_))
        ));
        assert_eq!(spool.depth(), 0);
    }

    #[test]
    fn a_tenant_share_is_kept_across_restarts_and_freed_when_events_are_sent() {
        let dir = tempdir().unwrap();
        let cfg = SpoolConfig {
            tenant_capacity_bytes: 1000,
            ..config(dir.path().into())
        };
        let for_tenant = |tenant, i| AuditEvent {
            tenant_id: Uuid::from_u128(tenant),
            ..event(i)
        };
        let spool = AuditSpool::open(cfg.clone()).unwrap();
        spool.append(for_tenant(1, 1)).unwrap();
        let Err(SpoolError::GapDeclared(gap)) = spool.append(for_tenant(1, 2)) else {
            panic!("the tenant share is full");
        };
        assert!(gap.contains(&Uuid::from_u128(1).to_string()), "{gap}");
        spool.append(for_tenant(2, 3)).unwrap();
        drop(spool);

        let spool = AuditSpool::open(cfg).unwrap();
        assert!(spool.append(for_tenant(1, 4)).is_err());
        for (cursor, _) in spool.drain_oldest(10) {
            spool.ack(cursor).unwrap();
        }
        assert!(spool.state.lock().tenant_bytes.is_empty());
        spool.append(for_tenant(1, 5)).unwrap();
    }

    #[test]
    fn regression_audit_spool_recovers_partial_trailing_record() {
        // regression for CAB-2227
        let dir = tempdir().unwrap();
        let spool = AuditSpool::open(config(dir.path().into())).unwrap();
        spool.append(event(1)).unwrap();
        drop(spool);
        let mut file = OpenOptions::new()
            .append(true)
            .open(segment_path(dir.path(), 1))
            .unwrap();
        file.write_all(br#"{"idempotency_key":"#).unwrap();
        file.sync_all().unwrap();

        let recovered = AuditSpool::open(config(dir.path().into())).unwrap();
        let drained = recovered.drain_oldest(10);
        assert_eq!(drained.len(), 1);
        assert_eq!(drained[0].1.resource_id, "tool-1");
    }

    /// A full disk cuts a write in the middle of a line. A file size limit does the same, but
    /// for the whole process, so the appends run in a child process of this test.
    #[cfg(unix)]
    #[test]
    fn regression_a_failed_append_does_not_stop_the_next_start() {
        const NAME: &str =
            "audit::spool::tests::regression_a_failed_append_does_not_stop_the_next_start";
        const DIR: &str = "STOA_TEST_AUDIT_SPOOL_DIR";
        if let Some(dir) = std::env::var_os(DIR) {
            return append_around_a_full_disk(dir.into());
        }
        let dir = tempdir().unwrap();
        let child = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--exact", NAME, "--nocapture"])
            .env(DIR, dir.path())
            .output()
            .unwrap();
        let stderr = String::from_utf8_lossy(&child.stderr);
        assert!(child.status.success(), "{stderr}");

        let recovered = AuditSpool::open(config(dir.path().into())).unwrap();
        assert_eq!(queued_tools(&recovered), ["tool-1", "tool-3"]);
    }

    #[cfg(unix)]
    fn append_around_a_full_disk(dir: PathBuf) {
        let limit_file_size = |bytes| {
            let limit = libc::rlimit {
                rlim_cur: bytes,
                rlim_max: libc::RLIM_INFINITY,
            };
            // SAFETY: plain libc calls with a valid pointer, in a process that runs one test.
            unsafe {
                libc::signal(libc::SIGXFSZ, libc::SIG_IGN);
                assert_eq!(libc::setrlimit(libc::RLIMIT_FSIZE, &limit), 0);
            }
        };
        let segment = segment_path(&dir, 1);
        let spool = AuditSpool::open(config(dir)).unwrap();
        spool.append(event(1)).unwrap();
        limit_file_size(fs::metadata(&segment).unwrap().len() + 10);
        // Longer than the limit: macOS does not count what the file already holds.
        let long = AuditEvent {
            reason: "x".repeat(1000),
            ..event(2)
        };
        assert!(spool.append(long).is_err());
        limit_file_size(libc::RLIM_INFINITY);
        spool.append(event(3)).unwrap();
        let on_disk = fs::metadata(&segment).unwrap().len();
        assert_eq!(spool.state.lock().bytes_on_disk, on_disk);
    }

    #[test]
    fn regression_nothing_is_appended_to_a_segment_that_cannot_be_restored() {
        let dir = tempdir().unwrap();
        let spool = AuditSpool::open(config(dir.path().into())).unwrap();
        spool.append(event(1)).unwrap();
        let (segment, aside) = (segment_path(dir.path(), 1), dir.path().join("aside"));
        let intact = fs::read(&segment).unwrap();
        let tear = || {
            fs::write(&segment, [&intact[..], br#"{"idempotency"#].concat()).unwrap();
            spool.state.lock().torn_segment = Some((1, intact.len() as u64));
        };

        // A directory in place of the file cannot be opened for writing, even by root.
        tear();
        fs::rename(&segment, &aside).unwrap();
        fs::create_dir(&segment).unwrap();
        let Err(SpoolError::GapDeclared(gap)) = spool.append(event(2)) else {
            panic!("the segment still ends with a partial line");
        };
        assert!(gap.starts_with("restore segment 1"), "{gap}");
        assert!(!segment_path(dir.path(), 2).exists());

        // Accepted again as soon as the segment can be restored.
        fs::remove_dir(&segment).unwrap();
        fs::rename(&aside, &segment).unwrap();
        spool.append(event(3)).unwrap();
        let on_disk = fs::metadata(&segment).unwrap().len();
        assert_eq!(spool.state.lock().bytes_on_disk, on_disk);
        let recovered = AuditSpool::open(config(dir.path().into())).unwrap();
        assert_eq!(queued_tools(&recovered), ["tool-1", "tool-3"]);

        // Nothing is left to restore once the segment is sent and removed.
        tear();
        for (cursor, _) in spool.drain_oldest(10) {
            spool.ack(cursor).unwrap();
        }
        spool.append(event(4)).unwrap();
        assert_eq!(queued_tools(&spool), ["tool-4"]);
    }

    fn queued_tools(spool: &AuditSpool) -> Vec<String> {
        let queued = spool.drain_oldest(10).into_iter();
        queued.map(|(_, event)| event.resource_id).collect()
    }

    #[test]
    fn regression_audit_event_wire_shape_matches_cp_schema() {
        // regression for CAB-2227
        let value = serde_json::to_value(event(1)).unwrap();
        let keys = value
            .as_object()
            .unwrap()
            .keys()
            .cloned()
            .collect::<BTreeSet<_>>();
        assert_eq!(
            keys,
            BTreeSet::from([
                "source".into(),
                "event_type".into(),
                "decision".into(),
                "reason".into(),
                "tenant_id".into(),
                "actor_id".into(),
                "session_id".into(),
                "resource_type".into(),
                "resource_id".into(),
                "tool_call_id".into(),
                "approval_id".into(),
                "policy_version".into(),
                "correlation_id".into(),
                "occurred_at".into(),
                "details".into(),
            ])
        );
        assert_eq!(value["decision"], "deny");
    }
}
