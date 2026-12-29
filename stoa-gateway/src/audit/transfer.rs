// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

//! Hash-chained audit journal for the file transfer lifecycle.
//!
//! Each [`TransferAuditEvent`] commits to its predecessor through `prev_hash`
//! and to its own content through `event_hash`: a lowercase hex SHA-256 of the
//! canonical JSON form of every other field (object keys sorted, compact output).
//! The JSON form is the contract shared with the control plane, described in
//! `specs/transfer-audit/README.md`.
//! [`verify_transfer_chain`] re-derives every hash and re-checks every field rule
//! without relying on the journal that produced the events. Every event of a
//! chain carries the `transfer_id` and `file_sha256` of the first event.
//!
//! The chain proves internal consistency only. A writer able to rewrite every
//! event from some point onwards, or to drop trailing events, produces a chain
//! that still verifies. Anchor [`TransferAuditJournal::head_hash`] outside the
//! journal to detect those rewrites.

use std::collections::BTreeSet;

use chrono::{DateTime, SecondsFormat, Utc};
use serde::{Deserialize, Deserializer, Serialize};
use sha2::{Digest, Sha256};
use thiserror::Error;

const SHA256_HEX_LEN: usize = 64;

/// Partial verdicts are allowed only for files strictly larger than 2 GiB.
pub const PARTIAL_VERDICT_THRESHOLD_BYTES: u64 = 2 * 1024 * 1024 * 1024;

/// Clock source for timestamps read from the host UTC clock.
pub const CLOCK_SOURCE_SYSTEM_UTC: &str = "system-utc";

/// Clock source for timestamps read from an NTP-disciplined UTC clock.
pub const CLOCK_SOURCE_NTP_UTC: &str = "ntp-utc";

/// Lifecycle stage recorded by one transfer audit event.
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TransferStage {
    /// The sender deposited the file.
    Deposit,
    /// Content scanning started.
    Scan,
    /// The scanner returned a verdict. Requires `verdict_scope`.
    Verdict,
    /// The file is held in quarantine.
    Quarantine,
    /// A named approver cleared the file. Requires a non-blank `approver`.
    Approval,
    /// The file became available to the recipient. Requires [`ReleaseMode::Pull`].
    Release,
}

/// Portion of the file covered by a verdict.
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum VerdictScope {
    /// The whole file was scanned.
    Complete,
    /// Only part of the file was scanned. The event must carry a
    /// `file_size_bytes` above [`PARTIAL_VERDICT_THRESHOLD_BYTES`].
    Partial,
}

/// Delivery mode of a released file.
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ReleaseMode {
    /// The recipient fetches the file. The gateway never pushes it.
    Pull,
}

/// Stage-specific metadata.
///
/// Each stage requires its own fields and refuses the others. An absent field is
/// left out of the JSON form, and an explicit `null` is refused.
#[derive(Clone, Debug, Default, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TransferMetadata {
    /// File size, on `Deposit` and `Verdict` events.
    #[serde(
        rename = "size_bytes",
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    pub file_size_bytes: Option<u64>,
    /// Name of the scanner, on `Scan` events.
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    pub scanner: Option<String>,
    /// Portion of the file scanned, on `Verdict` events.
    #[serde(
        rename = "scope",
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    pub verdict_scope: Option<VerdictScope>,
    /// Explanation for holding the file, on `Quarantine` events.
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    pub reason: Option<String>,
    /// Reviewer who cleared the file, on `Approval` events.
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    pub approver: Option<String>,
    /// Delivery mode, on `Release` events.
    #[serde(
        rename = "mode",
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    pub release_mode: Option<ReleaseMode>,
}

/// Read a field that is present, so that `null` is an error rather than `None`.
fn present<'de, D, T>(deserializer: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    T::deserialize(deserializer).map(Some)
}

/// One entry of a transfer audit chain.
///
/// Unknown fields are rejected on deserialization so that stored events cannot
/// carry data outside the hashed content.
#[derive(Clone, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TransferAuditEvent {
    /// Position in the chain, starting at 1 and increasing by exactly 1.
    pub seq: u64,
    pub transfer_id: String,
    #[serde(rename = "event_type")]
    pub stage: TransferStage,
    /// Lowercase hex SHA-256 of the transferred file.
    pub file_sha256: String,
    /// UTC timestamp in `YYYY-MM-DDTHH:MM:SS.ffffffZ` form.
    pub timestamp_utc: String,
    /// Clock that produced `timestamp_utc`, for example [`CLOCK_SOURCE_NTP_UTC`].
    pub clock_source: String,
    #[serde(rename = "payload")]
    pub metadata: TransferMetadata,
    /// `event_hash` of the previous event, or 64 zeros for the first event.
    pub prev_hash: String,
    /// Lowercase hex SHA-256 of the canonical JSON of every other field.
    pub event_hash: String,
}

impl TransferAuditEvent {
    /// Recompute the hash this event should carry in `event_hash`.
    pub fn compute_hash(&self) -> String {
        sha256_hex(self.canonical_json().as_bytes())
    }

    /// Compact JSON with sorted keys covering every field except `event_hash`.
    fn canonical_json(&self) -> String {
        // Exhaustive destructuring: a new field does not compile until it is hashed here.
        let Self {
            seq,
            transfer_id,
            stage,
            file_sha256,
            timestamp_utc,
            clock_source,
            metadata,
            prev_hash,
            event_hash: _,
        } = self;
        let mut value = serde_json::json!({
            "seq": seq,
            "transfer_id": transfer_id,
            "event_type": stage,
            "file_sha256": file_sha256,
            "timestamp_utc": timestamp_utc,
            "clock_source": clock_source,
            "payload": metadata,
            "prev_hash": prev_hash,
        });
        value.sort_all_objects();
        value.to_string()
    }
}

/// Summary of a verified transfer audit chain.
#[derive(Clone, Debug, Eq, PartialEq, Serialize, Deserialize)]
pub struct TransferVerificationSummary {
    pub event_count: usize,
    pub transfer_id: String,
    pub head_hash: String,
    /// Distinct clock sources in lexicographic order.
    pub clock_sources: Vec<String>,
}

/// Failure to append, export, parse or verify a transfer audit chain.
#[derive(Clone, Debug, Eq, PartialEq, Error)]
pub enum TransferChainError {
    #[error("transfer audit chain is empty")]
    EmptyChain,
    #[error("event {seq}: failed to serialize transfer audit event")]
    SerializationFailed { seq: u64 },
    #[error("invalid transfer audit event on JSONL line {line}")]
    InvalidJsonLine { line: usize },
    #[error("event {seq}: transfer_id {actual:?} differs from the first event's {expected:?}")]
    TransferIdMismatch {
        seq: u64,
        expected: String,
        actual: String,
    },
    #[error("event {seq}: file_sha256 {actual:?} differs from the first event's {expected:?}")]
    FileSha256Mismatch {
        seq: u64,
        expected: String,
        actual: String,
    },
    #[error("transfer audit head hash does not match the expected hash")]
    HeadHashMismatch,
    #[error("transfer audit sequence out of order: expected {expected}, found {found}")]
    OutOfSequence { expected: u64, found: u64 },
    #[error("transfer audit sequence is exhausted")]
    SequenceExhausted,
    #[error("event {seq}: the first event must have a prev_hash of 64 zeros")]
    InvalidGenesis { seq: u64 },
    #[error("event {seq}: prev_hash does not match the previous event_hash")]
    BrokenLink { seq: u64 },
    #[error("event {seq}: event_hash does not match the event content")]
    HashMismatch { seq: u64 },
    #[error("event {seq}: transfer_id is blank")]
    BlankTransferId { seq: u64 },
    #[error("event {seq}: file_sha256 must be 64 lowercase hex characters")]
    InvalidFileDigest { seq: u64 },
    #[error("event {seq}: timestamp_utc must have the form YYYY-MM-DDTHH:MM:SS.ffffffZ")]
    InvalidTimestamp { seq: u64 },
    #[error("event {seq}: clock_source is blank")]
    BlankClockSource { seq: u64 },
    #[error("event {seq}: verdict events require a scope")]
    MissingVerdictScope { seq: u64 },
    #[error("event {seq}: partial verdicts require size_bytes above 2 GiB")]
    InvalidPartialVerdict { seq: u64 },
    #[error("event {seq}: approval events require a non-blank approver")]
    MissingApprover { seq: u64 },
    #[error("event {seq}: release events require mode pull")]
    InvalidReleaseMode { seq: u64 },
    #[error("event {seq}: {field} is required on {stage:?} events")]
    MissingMetadata {
        seq: u64,
        stage: TransferStage,
        field: &'static str,
    },
    #[error("event {seq}: {field} is not allowed on {stage:?} events")]
    UnexpectedMetadata {
        seq: u64,
        stage: TransferStage,
        field: &'static str,
    },
}

/// Append-only, in-memory transfer audit chain.
///
/// The journal assigns `seq`, `prev_hash`, `timestamp_utc`, `clock_source` and
/// `event_hash` itself and rejects any event that [`verify_transfer_chain`]
/// would reject. The first event fixes the `transfer_id` and `file_sha256` of
/// the chain. A rejected append leaves the chain unchanged.
#[derive(Clone, Debug)]
pub struct TransferAuditJournal {
    clock_source: String,
    events: Vec<TransferAuditEvent>,
}

impl TransferAuditJournal {
    /// Create an empty journal whose timestamps come from `clock_source`.
    pub fn new(clock_source: impl Into<String>) -> Self {
        Self {
            clock_source: clock_source.into(),
            events: Vec::new(),
        }
    }

    /// Append an event timestamped with the current UTC time.
    pub fn append(
        &mut self,
        transfer_id: impl Into<String>,
        stage: TransferStage,
        file_sha256: impl Into<String>,
        metadata: TransferMetadata,
    ) -> Result<&TransferAuditEvent, TransferChainError> {
        self.append_at(transfer_id, stage, file_sha256, metadata, Utc::now())
    }

    /// Append an event timestamped with `timestamp`, read from this journal's clock source.
    pub fn append_at(
        &mut self,
        transfer_id: impl Into<String>,
        stage: TransferStage,
        file_sha256: impl Into<String>,
        metadata: TransferMetadata,
        timestamp: DateTime<Utc>,
    ) -> Result<&TransferAuditEvent, TransferChainError> {
        let (seq, prev_hash) = match self.events.last() {
            Some(last) => (
                last.seq
                    .checked_add(1)
                    .ok_or(TransferChainError::SequenceExhausted)?,
                last.event_hash.clone(),
            ),
            None => (1, genesis_prev_hash()),
        };
        let mut event = TransferAuditEvent {
            seq,
            transfer_id: transfer_id.into(),
            stage,
            file_sha256: file_sha256.into(),
            timestamp_utc: timestamp.to_rfc3339_opts(SecondsFormat::Micros, true),
            clock_source: self.clock_source.clone(),
            metadata,
            prev_hash,
            event_hash: String::new(),
        };
        validate_fields(&event)?;
        if let Some(first) = self.events.first() {
            validate_identity(first, &event)?;
        }
        event.event_hash = event.compute_hash();
        let index = self.events.len();
        self.events.push(event);
        Ok(&self.events[index])
    }

    /// Events in append order.
    pub fn events(&self) -> &[TransferAuditEvent] {
        &self.events
    }

    /// Export one compact, sorted JSON object per line, each followed by LF.
    pub fn to_jsonl(&self) -> Result<String, TransferChainError> {
        let mut output = String::new();
        for event in &self.events {
            let mut value = serde_json::to_value(event)
                .map_err(|_| TransferChainError::SerializationFailed { seq: event.seq })?;
            value.sort_all_objects();
            output.push_str(&value.to_string());
            output.push('\n');
        }
        Ok(output)
    }

    /// `event_hash` of the latest event, to anchor outside the journal.
    pub fn head_hash(&self) -> Option<&str> {
        self.events.last().map(|event| event.event_hash.as_str())
    }

    /// Verify the whole chain held by this journal.
    pub fn verify(&self) -> Result<(), TransferChainError> {
        verify_transfer_chain(&self.events)
    }
}

/// Parse and verify a single transfer's chain. A final newline is optional.
pub fn parse_transfer_jsonl(input: &str) -> Result<Vec<TransferAuditEvent>, TransferChainError> {
    if input.trim().is_empty() {
        return Err(TransferChainError::EmptyChain);
    }
    let mut events = Vec::new();
    for (index, line) in input.lines().enumerate() {
        let event = serde_json::from_str(line)
            .map_err(|_| TransferChainError::InvalidJsonLine { line: index + 1 })?;
        events.push(event);
    }
    verify_transfer_chain(&events)?;
    Ok(events)
}

/// Verify JSONL and summarize the chain. Supply an independently stored head
/// hash to detect a missing suffix or a rewritten chain.
pub fn verify_transfer_jsonl(
    input: &str,
    expected_head_hash: Option<&str>,
) -> Result<TransferVerificationSummary, TransferChainError> {
    let events = parse_transfer_jsonl(input)?;
    let head = events.last().ok_or(TransferChainError::EmptyChain)?;
    if expected_head_hash.is_some_and(|expected| expected != head.event_hash) {
        return Err(TransferChainError::HeadHashMismatch);
    }
    let sources: BTreeSet<_> = events.iter().map(|event| &event.clock_source).collect();
    Ok(TransferVerificationSummary {
        event_count: events.len(),
        transfer_id: head.transfer_id.clone(),
        head_hash: head.event_hash.clone(),
        clock_sources: sources.into_iter().cloned().collect(),
    })
}

/// `prev_hash` carried by the first event of a chain.
pub fn genesis_prev_hash() -> String {
    "0".repeat(SHA256_HEX_LEN)
}

/// Verify a transfer audit chain from its first event.
///
/// For each event, in order: the sequence number, the link to the previous
/// event, the field rules enforced by [`TransferAuditJournal`], the recomputed
/// `event_hash`, then the `transfer_id` and `file_sha256` fixed by the first
/// event. The first failure is returned.
pub fn verify_transfer_chain(events: &[TransferAuditEvent]) -> Result<(), TransferChainError> {
    let Some(first) = events.first() else {
        return Err(TransferChainError::EmptyChain);
    };
    let genesis = genesis_prev_hash();
    let mut expected_prev: &str = &genesis;
    for (index, event) in events.iter().enumerate() {
        let expected =
            u64::try_from(index + 1).map_err(|_| TransferChainError::SequenceExhausted)?;
        let seq = event.seq;
        if seq != expected {
            return Err(TransferChainError::OutOfSequence {
                expected,
                found: seq,
            });
        }
        if event.prev_hash != expected_prev {
            return Err(if seq == 1 {
                TransferChainError::InvalidGenesis { seq }
            } else {
                TransferChainError::BrokenLink { seq }
            });
        }
        validate_fields(event)?;
        if event.compute_hash() != event.event_hash {
            return Err(TransferChainError::HashMismatch { seq });
        }
        validate_identity(first, event)?;
        expected_prev = &event.event_hash;
    }
    Ok(())
}

/// Reject an event whose `transfer_id` or `file_sha256` differs from the first event's.
fn validate_identity(
    first: &TransferAuditEvent,
    event: &TransferAuditEvent,
) -> Result<(), TransferChainError> {
    let seq = event.seq;
    if event.transfer_id != first.transfer_id {
        return Err(TransferChainError::TransferIdMismatch {
            seq,
            expected: first.transfer_id.clone(),
            actual: event.transfer_id.clone(),
        });
    }
    if event.file_sha256 != first.file_sha256 {
        return Err(TransferChainError::FileSha256Mismatch {
            seq,
            expected: first.file_sha256.clone(),
            actual: event.file_sha256.clone(),
        });
    }
    Ok(())
}

fn validate_fields(event: &TransferAuditEvent) -> Result<(), TransferChainError> {
    let seq = event.seq;
    if is_blank(&event.transfer_id) {
        return Err(TransferChainError::BlankTransferId { seq });
    }
    if !is_sha256_hex(&event.file_sha256) {
        return Err(TransferChainError::InvalidFileDigest { seq });
    }
    if !is_utc_timestamp(&event.timestamp_utc) {
        return Err(TransferChainError::InvalidTimestamp { seq });
    }
    if is_blank(&event.clock_source) {
        return Err(TransferChainError::BlankClockSource { seq });
    }
    validate_metadata(seq, event.stage, &event.metadata)
}

fn validate_metadata(
    seq: u64,
    stage: TransferStage,
    metadata: &TransferMetadata,
) -> Result<(), TransferChainError> {
    let unexpected = |field| TransferChainError::UnexpectedMetadata { seq, stage, field };

    if stage == TransferStage::Verdict {
        match metadata.verdict_scope {
            None => return Err(TransferChainError::MissingVerdictScope { seq }),
            Some(VerdictScope::Partial)
                if !metadata
                    .file_size_bytes
                    .is_some_and(|size| size > PARTIAL_VERDICT_THRESHOLD_BYTES) =>
            {
                return Err(TransferChainError::InvalidPartialVerdict { seq });
            }
            Some(_) => {}
        }
    } else if metadata.verdict_scope.is_some() {
        return Err(unexpected("scope"));
    }

    if stage == TransferStage::Approval {
        if !metadata
            .approver
            .as_deref()
            .is_some_and(|approver| !is_blank(approver))
        {
            return Err(TransferChainError::MissingApprover { seq });
        }
    } else if metadata.approver.is_some() {
        return Err(unexpected("approver"));
    }

    if stage == TransferStage::Release {
        if metadata.release_mode != Some(ReleaseMode::Pull) {
            return Err(TransferChainError::InvalidReleaseMode { seq });
        }
    } else if metadata.release_mode.is_some() {
        return Err(unexpected("mode"));
    }

    let filled = |text: &Option<String>| text.as_deref().map(|text| !is_blank(text));
    let sized = matches!(stage, TransferStage::Deposit | TransferStage::Verdict);
    let scanned = stage == TransferStage::Scan;
    let held = stage == TransferStage::Quarantine;
    for (field, expected, valid) in [
        ("size_bytes", sized, metadata.file_size_bytes.map(|_| true)),
        ("scanner", scanned, filled(&metadata.scanner)),
        ("reason", held, filled(&metadata.reason)),
    ] {
        if expected && valid != Some(true) {
            return Err(TransferChainError::MissingMetadata { seq, stage, field });
        }
        if !expected && valid.is_some() {
            return Err(unexpected(field));
        }
    }

    Ok(())
}

fn is_sha256_hex(value: &str) -> bool {
    value.len() == SHA256_HEX_LEN
        && value
            .bytes()
            .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

/// Same rule as the control plane, which also counts U+001C to U+001F as blank.
fn is_blank(text: &str) -> bool {
    text.chars()
        .all(|c| c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c))
}

fn is_utc_timestamp(value: &str) -> bool {
    // Six fraction digits: any other precision changes the length. No leap second.
    value.len() == "YYYY-MM-DDTHH:MM:SS.ffffffZ".len()
        && value.as_bytes()[10] == b'T'
        && value.as_bytes()[17] < b'6'
        && value.ends_with('Z')
        && DateTime::parse_from_rfc3339(value).is_ok()
}

fn sha256_hex(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut hex = String::with_capacity(SHA256_HEX_LEN);
    for byte in Sha256::digest(bytes) {
        hex.push(char::from(DIGITS[usize::from(byte >> 4)]));
        hex.push(char::from(DIGITS[usize::from(byte & 0x0f)]));
    }
    hex
}

#[cfg(test)]
mod tests {
    use super::*;

    const TRANSFER: &str = "transfer-1";
    const LARGE_FILE_BYTES: u64 = 3 * 1024 * 1024 * 1024;

    /// In-place edit applied to one event of a valid chain.
    type Tamper = fn(&mut TransferAuditEvent);

    fn file_digest() -> String {
        sha256_hex(b"file content")
    }

    fn sized() -> TransferMetadata {
        TransferMetadata {
            file_size_bytes: Some(LARGE_FILE_BYTES),
            ..TransferMetadata::default()
        }
    }

    fn scanned() -> TransferMetadata {
        TransferMetadata {
            scanner: Some("scanner-a".into()),
            ..TransferMetadata::default()
        }
    }

    /// Deposit -> Scan -> Verdict(Partial, 3 GiB) -> Quarantine -> Approval -> Release(Pull).
    fn lifecycle() -> TransferAuditJournal {
        let file = file_digest();
        let mut journal = TransferAuditJournal::new(CLOCK_SOURCE_NTP_UTC);
        journal
            .append(TRANSFER, TransferStage::Deposit, &file, sized())
            .unwrap();
        journal
            .append(TRANSFER, TransferStage::Scan, &file, scanned())
            .unwrap();
        journal
            .append(
                TRANSFER,
                TransferStage::Verdict,
                &file,
                TransferMetadata {
                    verdict_scope: Some(VerdictScope::Partial),
                    ..sized()
                },
            )
            .unwrap();
        journal
            .append(
                TRANSFER,
                TransferStage::Quarantine,
                &file,
                TransferMetadata {
                    reason: Some("partial verdict".into()),
                    ..TransferMetadata::default()
                },
            )
            .unwrap();
        journal
            .append(
                TRANSFER,
                TransferStage::Approval,
                &file,
                TransferMetadata {
                    approver: Some("reviewer-a".into()),
                    ..TransferMetadata::default()
                },
            )
            .unwrap();
        journal
            .append(
                TRANSFER,
                TransferStage::Release,
                &file,
                TransferMetadata {
                    release_mode: Some(ReleaseMode::Pull),
                    ..TransferMetadata::default()
                },
            )
            .unwrap();
        journal
    }

    fn chain() -> Vec<TransferAuditEvent> {
        lifecycle().events().to_vec()
    }

    /// Recompute `event_hash` after an edit, as a writer forging an event would.
    fn reseal(event: &mut TransferAuditEvent) {
        event.event_hash = event.compute_hash();
    }

    /// Reseal `events[from]` and relink every later event, as a writer
    /// rewriting the chain from that point would.
    fn reseal_from(events: &mut [TransferAuditEvent], from: usize) {
        reseal(&mut events[from]);
        for index in from + 1..events.len() {
            events[index].prev_hash = events[index - 1].event_hash.clone();
            reseal(&mut events[index]);
        }
    }

    #[test]
    fn regression_cab3344_payload_fields_follow_the_shared_schema() {
        let mut journal = TransferAuditJournal::new(CLOCK_SOURCE_NTP_UTC);
        let blank = Some(" \u{1c}\u{1f}".to_owned());
        for (stage, metadata, field) in [
            (
                TransferStage::Deposit,
                TransferMetadata::default(),
                "size_bytes",
            ),
            (TransferStage::Scan, TransferMetadata::default(), "scanner"),
            (
                TransferStage::Scan,
                TransferMetadata {
                    scanner: blank.clone(),
                    ..Default::default()
                },
                "scanner",
            ),
            (
                TransferStage::Quarantine,
                TransferMetadata {
                    reason: blank,
                    ..Default::default()
                },
                "reason",
            ),
        ] {
            assert_eq!(
                journal.append(TRANSFER, stage, file_digest(), metadata),
                Err(TransferChainError::MissingMetadata {
                    seq: 1,
                    stage,
                    field
                })
            );
        }
        assert_eq!(
            journal.append(TRANSFER, TransferStage::Scan, file_digest(), sized()),
            Err(TransferChainError::UnexpectedMetadata {
                seq: 1,
                stage: TransferStage::Scan,
                field: "size_bytes",
            })
        );

        // The former field names and explicit nulls are not part of the format.
        let line = serde_json::to_string(&chain()[0]).unwrap();
        assert!(serde_json::from_str::<TransferAuditEvent>(&line).is_ok());
        for (from, to) in [
            ("\"event_type\"", "\"stage\""),
            ("\"payload\"", "\"metadata\""),
            ("\"payload\":{", "\"payload\":{\"approver\":null,"),
        ] {
            let edited = line.replacen(from, to, 1);
            assert_ne!(edited, line);
            assert!(serde_json::from_str::<TransferAuditEvent>(&edited).is_err());
        }
    }

    /// The gateway and the control plane share these vectors (CAB-3224).
    #[test]
    fn regression_cab3344_shared_vectors_round_trip() {
        const COMPLETE: &str =
            include_str!("../../../specs/transfer-audit/vectors/valid-complete.jsonl");
        const PARTIAL: &str =
            include_str!("../../../specs/transfer-audit/vectors/valid-partial-over-2gib.jsonl");
        const TAMPERED: &str =
            include_str!("../../../specs/transfer-audit/vectors/tampered-hash.jsonl");
        for (vector, head) in [
            (
                COMPLETE,
                "5a77b35748ae65f9dd3cfa7ea8eac21bb153dff6d222ad10ca7f9b4b63d7b3e3",
            ),
            (
                PARTIAL,
                "b3b6dc61a88b5e56ba52ae5f6fa1fb4a90e4693f3e2454b2438cdb8d6cf78db5",
            ),
        ] {
            assert!(verify_transfer_jsonl(vector, Some(head)).is_ok());
            // Appending the same events reproduces the vector byte for byte.
            let mut journal = TransferAuditJournal::new(CLOCK_SOURCE_NTP_UTC);
            for event in parse_transfer_jsonl(vector).unwrap() {
                let at = event.timestamp_utc.parse().unwrap();
                journal
                    .append_at(
                        event.transfer_id,
                        event.stage,
                        event.file_sha256,
                        event.metadata,
                        at,
                    )
                    .unwrap();
            }
            assert_eq!(journal.to_jsonl().unwrap(), vector);
        }
        assert_eq!(
            verify_transfer_jsonl(TAMPERED, None),
            Err(TransferChainError::HashMismatch { seq: 4 })
        );
    }

    #[test]
    fn regression_cab3149_lifecycle_round_trip() {
        let mut journal = lifecycle();
        let first = &mut journal.events[0];
        first.clock_source = CLOCK_SOURCE_SYSTEM_UTC.into();
        reseal(first);
        for index in 1..journal.events.len() {
            journal.events[index].prev_hash = journal.events[index - 1].event_hash.clone();
            reseal(&mut journal.events[index]);
        }

        let jsonl = journal.to_jsonl().unwrap();
        assert_eq!(jsonl.lines().count(), 6);
        assert_eq!(parse_transfer_jsonl(&jsonl).unwrap(), journal.events());
        let head = journal.head_hash().unwrap();
        let summary = verify_transfer_jsonl(&jsonl, Some(head)).unwrap();
        assert_eq!(summary.event_count, 6);
        assert_eq!(summary.transfer_id, TRANSFER);
        assert_eq!(summary.head_hash, head);
        assert_eq!(
            summary.clock_sources,
            [CLOCK_SOURCE_NTP_UTC, CLOCK_SOURCE_SYSTEM_UTC]
        );
        assert_eq!(verify_transfer_jsonl(jsonl.trim_end(), None), Ok(summary));
    }

    #[test]
    fn regression_cab3149_rejects_empty_jsonl() {
        for input in ["", " \t", "\n", " \r\n \n"] {
            assert_eq!(
                parse_transfer_jsonl(input),
                Err(TransferChainError::EmptyChain)
            );
            assert_eq!(
                verify_transfer_jsonl(input, None),
                Err(TransferChainError::EmptyChain)
            );
        }
    }

    #[test]
    fn regression_cab3149_rejects_malformed_and_blank_lines() {
        let jsonl = lifecycle().to_jsonl().unwrap();
        for invalid in ["{", "{}", "", "  "] {
            let input = jsonl.replacen('\n', &format!("\n{invalid}\n"), 1);
            assert_eq!(
                parse_transfer_jsonl(&input),
                Err(TransferChainError::InvalidJsonLine { line: 2 })
            );
        }
        assert!(verify_transfer_jsonl(&format!("{jsonl}\n"), None).is_err());
        assert!(verify_transfer_jsonl(&format!("\n{jsonl}"), None).is_err());
    }

    #[test]
    fn regression_cab3149_rejects_altered_line() {
        let jsonl = lifecycle().to_jsonl().unwrap();
        let altered = jsonl.replace("reviewer-a", "reviewer-b");
        assert_eq!(
            verify_transfer_jsonl(&altered, None),
            Err(TransferChainError::HashMismatch { seq: 5 })
        );
    }

    #[test]
    fn regression_cab3149_rejects_reordered_lines() {
        let jsonl = lifecycle().to_jsonl().unwrap();
        let mut lines: Vec<_> = jsonl.lines().collect();
        lines.swap(1, 2);
        assert_eq!(
            verify_transfer_jsonl(&lines.join("\n"), None),
            Err(TransferChainError::OutOfSequence {
                expected: 2,
                found: 3
            })
        );
    }

    #[test]
    fn regression_cab3149_rejects_deleted_lines() {
        let journal = lifecycle();
        let jsonl = journal.to_jsonl().unwrap();
        let mut lines: Vec<_> = jsonl.lines().collect();
        lines.pop();
        let prefix = lines.join("\n");
        assert!(verify_transfer_jsonl(&prefix, None).is_ok());
        assert_eq!(
            verify_transfer_jsonl(&prefix, journal.head_hash()),
            Err(TransferChainError::HeadHashMismatch)
        );
        lines.remove(2);
        assert_eq!(
            verify_transfer_jsonl(&lines.join("\n"), None),
            Err(TransferChainError::OutOfSequence {
                expected: 3,
                found: 4
            })
        );
    }

    #[test]
    fn regression_cab3149_rejects_mismatched_head() {
        let jsonl = lifecycle().to_jsonl().unwrap();
        assert_eq!(
            verify_transfer_jsonl(&jsonl, Some(&genesis_prev_hash())),
            Err(TransferChainError::HeadHashMismatch)
        );
    }

    #[test]
    fn regression_cab3149_rejects_mixed_transfer_ids() {
        let mut journal = lifecycle();
        let last = journal.events.last_mut().unwrap();
        last.transfer_id = "transfer-2".into();
        reseal(last);
        assert_eq!(
            parse_transfer_jsonl(&journal.to_jsonl().unwrap()),
            Err(TransferChainError::TransferIdMismatch {
                seq: 6,
                expected: TRANSFER.into(),
                actual: "transfer-2".into(),
            })
        );
    }

    #[test]
    fn regression_cab3153_journal_rejects_mixed_transfer_identity() {
        let file = file_digest();
        let other_file = sha256_hex(b"other content");
        let mut journal = TransferAuditJournal::new(CLOCK_SOURCE_NTP_UTC);
        journal
            .append(TRANSFER, TransferStage::Deposit, &file, sized())
            .unwrap();
        let head = journal.head_hash().unwrap().to_owned();

        let cases = [
            (
                "transfer-2",
                file.clone(),
                TransferChainError::TransferIdMismatch {
                    seq: 2,
                    expected: TRANSFER.into(),
                    actual: "transfer-2".into(),
                },
                r#"event 2: transfer_id "transfer-2" differs from the first event's "transfer-1""#
                    .to_owned(),
            ),
            (
                TRANSFER,
                other_file.clone(),
                TransferChainError::FileSha256Mismatch {
                    seq: 2,
                    expected: file.clone(),
                    actual: other_file.clone(),
                },
                format!(
                    "event 2: file_sha256 {other_file:?} differs from the first event's {file:?}"
                ),
            ),
        ];
        for (transfer_id, digest, expected, message) in cases {
            let error = journal
                .append(transfer_id, TransferStage::Scan, digest, scanned())
                .unwrap_err();
            assert_eq!(error, expected);
            assert_eq!(error.to_string(), message);
            assert_eq!(journal.events().len(), 1);
            assert_eq!(journal.head_hash(), Some(head.as_str()));
        }

        // An event that repeats the first event's identity resumes at seq 2.
        let scan = journal
            .append(TRANSFER, TransferStage::Scan, &file, scanned())
            .unwrap();
        assert_eq!((scan.seq, scan.prev_hash.as_str()), (2, head.as_str()));
        assert_eq!(journal.verify(), Ok(()));
    }

    #[test]
    fn regression_cab3153_verifier_rejects_mixed_transfer_identity() {
        let cases: [(Tamper, TransferChainError); 2] = [
            (
                |event| event.transfer_id = "transfer-2".into(),
                TransferChainError::TransferIdMismatch {
                    seq: 2,
                    expected: TRANSFER.into(),
                    actual: "transfer-2".into(),
                },
            ),
            (
                |event| event.file_sha256 = sha256_hex(b"other content"),
                TransferChainError::FileSha256Mismatch {
                    seq: 2,
                    expected: file_digest(),
                    actual: sha256_hex(b"other content"),
                },
            ),
        ];
        for (tamper, expected) in cases {
            // Rewrite every event from seq 2 onwards, so that only the identity
            // change remains to be detected.
            let mut journal = lifecycle();
            for event in &mut journal.events[1..] {
                tamper(event);
            }
            reseal_from(&mut journal.events, 1);
            assert_eq!(
                verify_transfer_chain(journal.events()),
                Err(expected.clone())
            );
            assert_eq!(
                verify_transfer_jsonl(&journal.to_jsonl().unwrap(), None),
                Err(expected)
            );
        }

        // The same rewrite of a non-identity field at seq 2 still verifies.
        let mut journal = lifecycle();
        journal.events[1].metadata.scanner = Some("scanner-b".into());
        reseal_from(&mut journal.events, 1);
        assert_eq!(verify_transfer_chain(journal.events()), Ok(()));
        assert!(verify_transfer_jsonl(&journal.to_jsonl().unwrap(), None).is_ok());
    }

    #[test]
    fn regression_cab3149_rejects_small_partial_verdicts() {
        for size in [1, PARTIAL_VERDICT_THRESHOLD_BYTES] {
            let mut journal = lifecycle();
            journal.events.truncate(3);
            let verdict = &mut journal.events[2];
            verdict.metadata.file_size_bytes = Some(size);
            reseal(verdict);
            assert_eq!(
                verify_transfer_jsonl(&journal.to_jsonl().unwrap(), None),
                Err(TransferChainError::InvalidPartialVerdict { seq: 3 })
            );
        }
    }

    #[test]
    fn regression_cab3149_rejects_non_pull_release() {
        let mut journal = lifecycle();
        let jsonl = journal.to_jsonl().unwrap().replace("\"pull\"", "\"push\"");
        assert_eq!(
            verify_transfer_jsonl(&jsonl, None),
            Err(TransferChainError::InvalidJsonLine { line: 6 })
        );
        let release = &mut journal.events[5];
        release.metadata.release_mode = None;
        reseal(release);
        assert_eq!(
            verify_transfer_jsonl(&journal.to_jsonl().unwrap(), None),
            Err(TransferChainError::InvalidReleaseMode { seq: 6 })
        );
    }

    #[test]
    fn regression_cab3149_canonical_lines_are_stable() {
        let mut journal = lifecycle();
        let jsonl = journal.to_jsonl().unwrap();
        journal.events = parse_transfer_jsonl(&jsonl).unwrap();
        assert_eq!(journal.to_jsonl().unwrap(), jsonl);
        assert!(jsonl.ends_with("}\n"));
        for (line, event) in jsonl.lines().zip(journal.events()) {
            let expected = event.canonical_json().replacen(
                "\"event_type\":",
                &format!("\"event_hash\":\"{}\",\"event_type\":", event.event_hash),
                1,
            );
            assert_eq!(line, expected);
        }
    }

    #[test]
    fn full_lifecycle_chain_verifies() {
        let journal = lifecycle();
        let events = journal.events();

        let stages: Vec<_> = events.iter().map(|event| event.stage).collect();
        assert_eq!(
            stages,
            [
                TransferStage::Deposit,
                TransferStage::Scan,
                TransferStage::Verdict,
                TransferStage::Quarantine,
                TransferStage::Approval,
                TransferStage::Release,
            ]
        );
        assert_eq!(events[0].prev_hash, "0".repeat(64));
        for (index, event) in events.iter().enumerate() {
            assert_eq!(event.seq, index as u64 + 1);
            assert!(is_sha256_hex(&event.event_hash));
            assert!(is_utc_timestamp(&event.timestamp_utc));
            assert_eq!(event.clock_source, CLOCK_SOURCE_NTP_UTC);
            if index > 0 {
                assert_eq!(event.prev_hash, events[index - 1].event_hash);
            }
        }
        let verdict = &events[2].metadata;
        assert_eq!(verdict.verdict_scope, Some(VerdictScope::Partial));
        assert!(verdict.file_size_bytes.unwrap() > PARTIAL_VERDICT_THRESHOLD_BYTES);
        assert_eq!(events[5].metadata.release_mode, Some(ReleaseMode::Pull));
        assert_eq!(journal.head_hash(), Some(events[5].event_hash.as_str()));
        assert_eq!(journal.verify(), Ok(()));
        assert_eq!(verify_transfer_chain(events), Ok(()));
    }

    #[test]
    fn tampered_fields_are_detected() {
        let cases: [(usize, Tamper); 7] = [
            (0, |event| event.transfer_id = "transfer-2".into()),
            (1, |event| event.file_sha256 = sha256_hex(b"other content")),
            (2, |event| {
                event.metadata.verdict_scope = Some(VerdictScope::Complete)
            }),
            (2, |event| {
                event.metadata.file_size_bytes = Some(LARGE_FILE_BYTES + 1)
            }),
            (3, |event| {
                event.timestamp_utc = "2020-01-01T00:00:00.000000Z".into()
            }),
            (4, |event| {
                event.metadata.approver = Some("reviewer-b".into())
            }),
            (5, |event| {
                event.clock_source = CLOCK_SOURCE_SYSTEM_UTC.into()
            }),
        ];
        for (index, tamper) in cases {
            let mut events = chain();
            tamper(&mut events[index]);
            assert_eq!(
                verify_transfer_chain(&events),
                Err(TransferChainError::HashMismatch {
                    seq: index as u64 + 1
                })
            );
        }
    }

    #[test]
    fn resealed_tampered_event_breaks_the_next_link() {
        let mut events = chain();
        events[1].metadata.scanner = Some("scanner-b".into());
        reseal(&mut events[1]);
        assert_eq!(
            verify_transfer_chain(&events),
            Err(TransferChainError::BrokenLink { seq: 3 })
        );
    }

    #[test]
    fn tampered_event_hash_is_detected() {
        let mut events = chain();
        events[3].event_hash = sha256_hex(b"forged");
        assert_eq!(
            verify_transfer_chain(&events),
            Err(TransferChainError::HashMismatch { seq: 4 })
        );

        let mut events = chain();
        events[5].event_hash = events[5].event_hash.to_uppercase();
        assert_eq!(
            verify_transfer_chain(&events),
            Err(TransferChainError::HashMismatch { seq: 6 })
        );
    }

    #[test]
    fn tampered_prev_hash_is_detected() {
        let mut events = chain();
        events[3].prev_hash = sha256_hex(b"forged");
        assert_eq!(
            verify_transfer_chain(&events),
            Err(TransferChainError::BrokenLink { seq: 4 })
        );

        // Resealing the event does not repair the link.
        reseal(&mut events[3]);
        assert_eq!(
            verify_transfer_chain(&events),
            Err(TransferChainError::BrokenLink { seq: 4 })
        );
    }

    #[test]
    fn wrong_genesis_prev_hash_is_detected() {
        let mut events = chain();
        events[0].prev_hash = sha256_hex(b"forged");
        reseal(&mut events[0]);
        assert_eq!(
            verify_transfer_chain(&events),
            Err(TransferChainError::InvalidGenesis { seq: 1 })
        );
    }

    #[test]
    fn deleted_event_is_detected_as_a_sequence_gap() {
        let mut events = chain();
        events.remove(2);
        assert_eq!(
            verify_transfer_chain(&events),
            Err(TransferChainError::OutOfSequence {
                expected: 3,
                found: 4
            })
        );

        let mut events = chain();
        events.remove(0);
        assert_eq!(
            verify_transfer_chain(&events),
            Err(TransferChainError::OutOfSequence {
                expected: 1,
                found: 2
            })
        );
    }

    #[test]
    fn renumbering_after_deletion_still_breaks_the_link() {
        let mut events = chain();
        events.remove(2);
        for event in &mut events[2..] {
            event.seq -= 1;
            reseal(event);
        }
        assert_eq!(
            verify_transfer_chain(&events),
            Err(TransferChainError::BrokenLink { seq: 3 })
        );
    }

    #[test]
    fn reordered_events_are_detected() {
        let mut events = chain();
        events.swap(1, 2);
        assert_eq!(
            verify_transfer_chain(&events),
            Err(TransferChainError::OutOfSequence {
                expected: 2,
                found: 3
            })
        );
    }

    #[test]
    fn empty_chain_is_rejected() {
        assert_eq!(
            verify_transfer_chain(&[]),
            Err(TransferChainError::EmptyChain)
        );
        assert_eq!(
            TransferAuditJournal::new(CLOCK_SOURCE_SYSTEM_UTC).verify(),
            Err(TransferChainError::EmptyChain)
        );
    }

    #[test]
    fn verifier_rejects_invalid_timestamps_and_blank_clock_source() {
        for timestamp in [
            "2026-12-20T10:00:00Z",
            "2026-12-20T10:00:00.000Z",
            "2026-12-20 10:00:00.000000Z",
            "2026-12-31T23:59:60.000000Z",
            "2026-12-20T10:00:00+02:00",
            "2026-12-20T10:00:00+00:00",
            "2026-12-20T10:00:00",
            "2026-13-20T10:00:00Z",
            "not a timestamp",
            "",
        ] {
            let mut events = chain();
            events[2].timestamp_utc = timestamp.into();
            reseal(&mut events[2]);
            assert_eq!(
                verify_transfer_chain(&events),
                Err(TransferChainError::InvalidTimestamp { seq: 3 }),
                "{timestamp:?}"
            );
        }

        for clock_source in ["", "   "] {
            let mut events = chain();
            events[4].clock_source = clock_source.into();
            reseal(&mut events[4]);
            assert_eq!(
                verify_transfer_chain(&events),
                Err(TransferChainError::BlankClockSource { seq: 5 })
            );
        }
    }

    #[test]
    fn verifier_rechecks_field_rules_on_resealed_events() {
        let cases: [(usize, Tamper, TransferChainError); 4] = [
            (
                0,
                |event| event.file_sha256 = event.file_sha256.to_uppercase(),
                TransferChainError::InvalidFileDigest { seq: 1 },
            ),
            (
                2,
                |event| event.metadata.file_size_bytes = Some(PARTIAL_VERDICT_THRESHOLD_BYTES),
                TransferChainError::InvalidPartialVerdict { seq: 3 },
            ),
            (
                4,
                |event| event.metadata.approver = None,
                TransferChainError::MissingApprover { seq: 5 },
            ),
            (
                5,
                |event| event.metadata.release_mode = None,
                TransferChainError::InvalidReleaseMode { seq: 6 },
            ),
        ];
        for (index, tamper, expected) in cases {
            let mut events = chain();
            tamper(&mut events[index]);
            reseal(&mut events[index]);
            assert_eq!(verify_transfer_chain(&events), Err(expected));
        }
    }

    #[test]
    fn journal_rejects_invalid_events_without_changing_the_chain() {
        let file = file_digest();
        let mut journal = TransferAuditJournal::new(CLOCK_SOURCE_SYSTEM_UTC);
        journal
            .append(TRANSFER, TransferStage::Deposit, &file, sized())
            .unwrap();
        let head = journal.head_hash().unwrap().to_owned();

        let cases = [
            (
                TransferStage::Scan,
                file.to_uppercase(),
                sized(),
                TransferChainError::InvalidFileDigest { seq: 2 },
            ),
            (
                TransferStage::Scan,
                file[..63].to_owned(),
                sized(),
                TransferChainError::InvalidFileDigest { seq: 2 },
            ),
            (
                TransferStage::Verdict,
                file.clone(),
                sized(),
                TransferChainError::MissingVerdictScope { seq: 2 },
            ),
            (
                TransferStage::Verdict,
                file.clone(),
                TransferMetadata {
                    verdict_scope: Some(VerdictScope::Partial),
                    file_size_bytes: Some(PARTIAL_VERDICT_THRESHOLD_BYTES),
                    ..TransferMetadata::default()
                },
                TransferChainError::InvalidPartialVerdict { seq: 2 },
            ),
            (
                TransferStage::Verdict,
                file.clone(),
                TransferMetadata {
                    verdict_scope: Some(VerdictScope::Partial),
                    ..TransferMetadata::default()
                },
                TransferChainError::InvalidPartialVerdict { seq: 2 },
            ),
            (
                TransferStage::Approval,
                file.clone(),
                TransferMetadata::default(),
                TransferChainError::MissingApprover { seq: 2 },
            ),
            (
                TransferStage::Approval,
                file.clone(),
                TransferMetadata {
                    approver: Some("  ".into()),
                    ..TransferMetadata::default()
                },
                TransferChainError::MissingApprover { seq: 2 },
            ),
            (
                TransferStage::Release,
                file.clone(),
                TransferMetadata::default(),
                TransferChainError::InvalidReleaseMode { seq: 2 },
            ),
            (
                TransferStage::Scan,
                file.clone(),
                TransferMetadata {
                    approver: Some("reviewer-a".into()),
                    ..TransferMetadata::default()
                },
                TransferChainError::UnexpectedMetadata {
                    seq: 2,
                    stage: TransferStage::Scan,
                    field: "approver",
                },
            ),
            (
                TransferStage::Quarantine,
                file.clone(),
                TransferMetadata {
                    release_mode: Some(ReleaseMode::Pull),
                    ..TransferMetadata::default()
                },
                TransferChainError::UnexpectedMetadata {
                    seq: 2,
                    stage: TransferStage::Quarantine,
                    field: "mode",
                },
            ),
            (
                TransferStage::Deposit,
                file.clone(),
                TransferMetadata {
                    verdict_scope: Some(VerdictScope::Complete),
                    ..TransferMetadata::default()
                },
                TransferChainError::UnexpectedMetadata {
                    seq: 2,
                    stage: TransferStage::Deposit,
                    field: "scope",
                },
            ),
        ];
        for (stage, digest, metadata, expected) in cases {
            assert_eq!(
                journal.append(TRANSFER, stage, digest, metadata),
                Err(expected)
            );
        }
        assert_eq!(
            journal.append(" \u{1c}", TransferStage::Scan, &file, scanned()),
            Err(TransferChainError::BlankTransferId { seq: 2 })
        );

        assert_eq!(journal.events().len(), 1);
        assert_eq!(journal.head_hash(), Some(head.as_str()));

        // A complete verdict accepts any size, and the chain resumes at seq 2.
        let verdict = journal
            .append(
                TRANSFER,
                TransferStage::Verdict,
                &file,
                TransferMetadata {
                    verdict_scope: Some(VerdictScope::Complete),
                    ..sized()
                },
            )
            .unwrap();
        assert_eq!(
            (verdict.seq, verdict.prev_hash.as_str()),
            (2, head.as_str())
        );
        assert_eq!(journal.verify(), Ok(()));
    }

    #[test]
    fn journal_rejects_a_blank_clock_source() {
        let mut journal = TransferAuditJournal::new(" ");
        assert_eq!(
            journal.append(TRANSFER, TransferStage::Deposit, file_digest(), sized()),
            Err(TransferChainError::BlankClockSource { seq: 1 })
        );
        assert!(journal.events().is_empty());
    }

    #[test]
    fn canonical_form_is_pinned() {
        let file = file_digest();
        let timestamp = DateTime::parse_from_rfc3339("2026-12-20T08:30:00Z")
            .unwrap()
            .with_timezone(&Utc);
        let mut journal = TransferAuditJournal::new(CLOCK_SOURCE_SYSTEM_UTC);
        let event = journal
            .append_at(
                TRANSFER,
                TransferStage::Deposit,
                &file,
                TransferMetadata {
                    file_size_bytes: Some(1024),
                    ..TransferMetadata::default()
                },
                timestamp,
            )
            .unwrap();

        let genesis = genesis_prev_hash();
        let expected = format!(
            concat!(
                r#"{{"clock_source":"system-utc","event_type":"deposit","file_sha256":"{file}","#,
                r#""payload":{{"size_bytes":1024}},"prev_hash":"{genesis}","seq":1,"#,
                r#""timestamp_utc":"2026-12-20T08:30:00.000000Z","transfer_id":"transfer-1"}}"#,
            ),
            file = file,
            genesis = genesis,
        );
        assert_eq!(event.canonical_json(), expected);
        assert_eq!(event.event_hash, sha256_hex(expected.as_bytes()));
    }

    #[test]
    fn stored_chain_verifies_after_a_json_round_trip() {
        let events = chain();
        let stored = serde_json::to_string(&events).unwrap();
        let loaded: Vec<TransferAuditEvent> = serde_json::from_str(&stored).unwrap();
        assert_eq!(loaded, events);
        assert_eq!(verify_transfer_chain(&loaded), Ok(()));

        let mut value = serde_json::to_value(&events[5]).unwrap();
        value["payload"]["mode"] = "push".into();
        assert!(serde_json::from_value::<TransferAuditEvent>(value).is_err());

        let mut value = serde_json::to_value(&events[0]).unwrap();
        value["unhashed"] = true.into();
        assert!(serde_json::from_value::<TransferAuditEvent>(value).is_err());
    }
}
