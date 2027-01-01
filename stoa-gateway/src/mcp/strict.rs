// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

//! Inspect decoded map keys before any Value (including serde_json's private
//! RawValue escape hatch) can consume them. Let serde enforce syntax, number
//! range and its normal recursion limit, even after finding a duplicate.

use axum::{
    response::{IntoResponse, Response},
    Json,
};
use serde::{
    de::{DeserializeOwned, MapAccess, SeqAccess, Visitor},
    Deserialize, Deserializer,
};
use serde_json::{value::RawValue, Value};
use std::{collections::HashSet, fmt};

#[derive(Default)]
struct Check {
    ambiguous: bool,
    items: Vec<Check>,
}

impl<'de> Deserialize<'de> for Check {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        d.deserialize_any(Keys)
    }
}

struct Keys;
impl<'de> Visitor<'de> for Keys {
    type Value = Check;
    fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("JSON")
    }
    fn visit_unit<E>(self) -> Result<Check, E> {
        Ok(Check::default())
    }
    fn visit_bool<E>(self, _: bool) -> Result<Check, E> {
        Ok(Check::default())
    }
    fn visit_str<E>(self, _: &str) -> Result<Check, E> {
        Ok(Check::default())
    }
    fn visit_i64<E>(self, _: i64) -> Result<Check, E> {
        Ok(Check::default())
    }
    fn visit_u64<E>(self, _: u64) -> Result<Check, E> {
        Ok(Check::default())
    }
    fn visit_f64<E>(self, _: f64) -> Result<Check, E> {
        Ok(Check::default())
    }

    fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> Result<Check, M::Error> {
        let mut keys = HashSet::new();
        let mut check = Check::default();
        while let Some(key) = map.next_key::<String>()? {
            check.ambiguous |= key.starts_with("$serde_json::private::") || !keys.insert(key);
            check.ambiguous |= map.next_value::<Check>()?.ambiguous;
        }
        Ok(check)
    }
    fn visit_seq<S: SeqAccess<'de>>(self, mut seq: S) -> Result<Check, S::Error> {
        let mut check = Check::default();
        while let Some(item) = seq.next_element::<Check>()? {
            check.ambiguous |= item.ambiguous;
            check.items.push(item);
        }
        Ok(check)
    }
}

/// Read only this raw claim. In particular, do not impose new rules on
/// resource_access or on unknown issuer-specific claims.
pub(crate) fn valid_details(token: &str) -> bool {
    use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
    #[derive(Deserialize)]
    struct Payload<'a> {
        #[serde(borrow)]
        authorization_details: Option<&'a RawValue>,
    }
    let Some(payload) = token
        .split('.')
        .nth(1)
        .and_then(|s| URL_SAFE_NO_PAD.decode(s).ok())
    else {
        return false;
    };
    serde_json::from_slice::<Payload>(&payload).is_ok_and(|p| {
        p.authorization_details
            .is_none_or(|raw| serde_json::from_str::<Check>(raw.get()).is_ok_and(|c| !c.ambiguous))
    })
}

pub(crate) type Item = Result<Value, Option<Value>>;

pub(crate) enum Rpc {
    Single(Item),
    Batch(Vec<Item>),
}

/// Never deserialize an ambiguous object as a Value, even to get its ID.
/// The derived struct also rejects repeated (including escaped) id fields.
pub(crate) fn id(raw: &[u8]) -> Option<Value> {
    #[derive(Deserialize)]
    struct Envelope<'a> {
        #[serde(borrow)]
        id: &'a RawValue,
    }
    let id = serde_json::from_slice::<Envelope>(raw).ok()?.id.get();
    if serde_json::from_str::<Check>(id).ok()?.ambiguous {
        return None;
    }
    serde_json::from_str(id).ok()
}

// A RawValue covering an entire item can itself fail on a nested
// private key. Split only after serde validated the complete array.
fn elements(bytes: &[u8]) -> impl Iterator<Item = &[u8]> {
    let start = bytes.iter().position(|b| *b == b'[').unwrap_or_default() + 1;
    let end = bytes.iter().rposition(|b| *b == b']').unwrap_or_default();
    let mut depth = 0usize;
    let mut quoted = false;
    let mut escaped = false;
    bytes[start..end].split(move |&b| {
        if escaped {
            escaped = false;
        } else if b == b'"' {
            quoted = !quoted;
        } else if quoted {
            escaped = b == b'\\';
        } else {
            match b {
                b'[' | b'{' => depth += 1,
                b']' | b'}' => depth -= 1,
                b',' if depth == 0 => return true,
                _ => {}
            }
        }
        false
    })
}

pub(crate) fn rpc(bytes: &[u8]) -> serde_json::Result<Rpc> {
    fn item(bytes: &[u8], check: Check) -> serde_json::Result<Item> {
        if check.ambiguous {
            return Ok(Err(id(bytes)));
        }
        serde_json::from_slice(bytes).map(Ok)
    }
    let check = serde_json::from_slice::<Check>(bytes)?;
    if bytes.iter().find(|c| !c.is_ascii_whitespace()) == Some(&b'[') {
        let raw = elements(bytes);
        let items = raw
            .zip(check.items)
            .map(|(r, c)| item(r, c))
            .collect::<Result<_, _>>()?;
        Ok(Rpc::Batch(items))
    } else {
        item(bytes, check).map(Rpc::Single)
    }
}

pub(crate) fn rest<T: DeserializeOwned>(bytes: &[u8]) -> Result<Option<T>, Response> {
    let Json(check) = Json::<Check>::from_bytes(bytes).map_err(IntoResponse::into_response)?;
    if check.ambiguous {
        return Ok(None);
    }
    Json::<T>::from_bytes(bytes)
        .map(|Json(t)| Some(t))
        .map_err(IntoResponse::into_response)
}

/// Keep axum's request size limit and JSON media type requirement without
/// invoking its RawValue decoder before the duplicate check.
pub struct JsonBytes(pub(crate) axum::body::Bytes);

#[axum::async_trait]
impl<S: Send + Sync> axum::extract::FromRequest<S> for JsonBytes {
    type Rejection = Response;
    async fn from_request(req: axum::extract::Request, state: &S) -> Result<Self, Self::Rejection> {
        let mime = req
            .headers()
            .get(axum::http::header::CONTENT_TYPE)
            .and_then(|h| h.to_str().ok())
            .unwrap_or_default()
            .split(';')
            .next()
            .unwrap_or_default()
            .trim()
            .to_ascii_lowercase();
        if !(mime == "application/json"
            || mime.starts_with("application/") && mime.ends_with("+json"))
        {
            return Err((
                axum::http::StatusCode::UNSUPPORTED_MEDIA_TYPE,
                "Expected request with `Content-Type: application/json`",
            )
                .into_response());
        }
        axum::body::Bytes::from_request(req, state)
            .await
            .map(Self)
            .map_err(IntoResponse::into_response)
    }
}
