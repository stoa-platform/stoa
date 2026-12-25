pub(crate) mod decision_journal;
pub mod emitter;
pub mod event;
pub mod forwarder;
pub mod spool;
pub mod transfer;

pub use decision_journal::verify_decision_record;
pub use emitter::{AuditEmitter, EmitError};
pub use event::{AuditDecision, AuditEvent};
pub use forwarder::AuditForwarder;
pub use spool::{AuditSpool, SpoolConfig, SpoolCursor, SpoolError};
pub use transfer::{parse_transfer_jsonl, verify_transfer_jsonl, TransferVerificationSummary};
