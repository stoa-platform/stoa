//! Optional MCP evidence in X-Stoa-Source-Rights-Evidence (compact JWS).
//! The protected header carries the key ID, the payload uses RFC 3339 times,
//! and the signature covers both encoded segments. Only the configured
//! evidence keys are consulted. Rego decides how to interpret the observation.
use crate::control_plane::PolicyTrustStore;
use axum::http::HeaderMap;
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use chrono::{DateTime, Utc};
use jsonwebtoken::{crypto, Algorithm};
use serde::{Deserialize, Serialize};
use serde_json::Value;

const HEADER: &str = "x-stoa-source-rights-evidence";
const MAX_BYTES: usize = 4096;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ProtectedHeader {
    alg: Algorithm,
    typ: String,
    kid: String,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(rename_all = "kebab-case")]
enum TdmPolicy {
    Allow,
    OptOut,
    Unknown,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct SourceRightsEvidence {
    issuer: String,
    source_url: String,
    tdm_policy: TdmPolicy,
    issued_at: DateTime<Utc>,
    expires_at: DateTime<Utc>,
}

#[derive(Clone, Debug, Default, Serialize)]
pub(crate) struct SourceRightsContext {
    verified: bool,
    expired: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    key_id: Option<String>,
    #[serde(flatten)]
    evidence: Option<SourceRightsEvidence>,
}

pub(crate) fn context(
    store: Option<&PolicyTrustStore>,
    headers: &HeaderMap,
    args: &Value,
) -> Option<SourceRightsContext> {
    let store = store?;
    let mut values = headers.get_all(HEADER).iter();
    let value = values.next()?;
    if value.len() > MAX_BYTES || values.next().is_some() {
        return Some(SourceRightsContext::default());
    }
    let verified = value.to_str().ok().and_then(|jws| verify(store, jws, args));
    Some(verified.unwrap_or_default())
}

fn verify(store: &PolicyTrustStore, jws: &str, args: &Value) -> Option<SourceRightsContext> {
    let (message, signature) = jws.rsplit_once('.')?;
    let (protected, payload) = message.split_once('.')?;
    let header: ProtectedHeader =
        serde_json::from_slice(&URL_SAFE_NO_PAD.decode(protected).ok()?).ok()?;
    if header.alg != Algorithm::EdDSA || header.typ != "stoa-source-rights+jws" {
        return None;
    }
    let trust = store.current()?;
    let key = trust.key(&header.kid)?;
    if !crypto::verify(signature, message.as_bytes(), key, Algorithm::EdDSA).ok()? {
        return None;
    }
    let evidence: SourceRightsEvidence =
        serde_json::from_slice(&URL_SAFE_NO_PAD.decode(payload).ok()?).ok()?;
    // Bind to the actual arguments after guardrails. Ambiguous targets are unsupported.
    let target = match (args.get("url"), args.get("source_url")) {
        (Some(url), None) | (None, Some(url)) => url.as_str()?,
        _ => return None,
    };
    let now = Utc::now();
    if evidence.source_url != target
        || !matches!(url::Url::parse(target).ok()?.scheme(), "http" | "https")
        || evidence.issuer.trim().is_empty()
        || evidence.issued_at > now
        || evidence.issued_at >= evidence.expires_at
    {
        return None;
    }
    if evidence.expires_at <= now {
        return Some(SourceRightsContext {
            expired: true,
            ..Default::default()
        });
    }
    Some(SourceRightsContext {
        verified: true,
        expired: false,
        key_id: Some(header.kid),
        evidence: Some(evidence),
    })
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use crate::auth::jwt::tests::policy;
    use jsonwebtoken::{EncodingKey, Header};
    use serde_json::json;

    pub(crate) fn claims() -> Value {
        let now = Utc::now();
        json!({"issuer":"observer", "source_url":"https://example.org/page",
            "tdm_policy":"opt-out", "issued_at":now, "expires_at":now + chrono::Duration::minutes(5)})
    }

    pub(crate) fn sign(payload: &Value) -> String {
        let mut header = Header::new(Algorithm::EdDSA);
        header.typ = Some("stoa-source-rights+jws".into());
        header.kid = Some("cp-policy-202611-1".into());
        let key = EncodingKey::from_ed_der(&URL_SAFE_NO_PAD.decode(policy::KEY_DER).unwrap());
        jsonwebtoken::encode(&header, payload, &key).unwrap()
    }

    fn evaluate(values: &[&str]) -> Value {
        let file = tempfile::NamedTempFile::new().unwrap();
        std::fs::write(file.path(), policy::JWKS).unwrap();
        let store = PolicyTrustStore::open(file.path());
        let mut headers = HeaderMap::new();
        for v in values {
            headers.append(HEADER, v.parse().unwrap());
        }
        let args = json!({"source_url":"https://example.org/page"});
        assert!(context(None, &headers, &args).is_none());
        json!(context(Some(&store), &headers, &args))
    }

    #[test]
    fn missing_evidence_is_absent() {
        assert!(evaluate(&[]).is_null());
    }

    #[test]
    fn tampered_payload_or_wrong_type_reveals_no_claims() {
        let mut payload = claims();
        let signed = sign(&payload);
        payload["tdm_policy"] = json!("allow");
        let (_, sig) = signed.rsplit_once('.').unwrap();
        let changed = sign(&payload);
        let (message, _) = changed.rsplit_once('.').unwrap();
        for token in [format!("{message}.{sig}"), policy::sign(&payload)] {
            let result = evaluate(&[&token]);
            assert_eq!(result, json!({"verified":false,"expired":false}));
        }
    }

    #[test]
    fn expired_and_future_evidence_reveal_no_claims() {
        let mut payload = claims();
        let now = Utc::now();
        payload["issued_at"] = json!(now - chrono::Duration::hours(1));
        payload["expires_at"] = json!(now);
        let expired = evaluate(&[&sign(&payload)]);
        assert_eq!(expired, json!({"verified":false,"expired":true}));
        payload["issued_at"] = json!(now + chrono::Duration::hours(1));
        payload["expires_at"] = json!(now + chrono::Duration::hours(2));
        let future = evaluate(&[&sign(&payload)]);
        assert_eq!(future, json!({"verified":false,"expired":false}));
    }

    #[test]
    fn malformed_oversized_and_duplicate_headers_are_unverified() {
        let token = sign(&claims());
        let mut large = claims();
        large["issuer"] = json!("x".repeat(MAX_BYTES));
        for value in ["", "bad", "a.b.c", &sign(&large)] {
            assert_eq!(evaluate(&[value])["verified"], false);
        }
        assert_eq!(evaluate(&[&token, &token])["verified"], false);
    }
}
