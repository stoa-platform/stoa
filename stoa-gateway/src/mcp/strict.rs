// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

//! Inspect decoded keys before Value can interpret serde_json's private keys.
//! serde_json owns the grammar, number range and depth limit. The visitor
//! associates each numeric callback with its original token in input order.

use axum::{
    response::{IntoResponse, Response},
    Json,
};
use serde::{
    de::{DeserializeOwned, DeserializeSeed, Error, MapAccess, SeqAccess, Visitor},
    Deserialize, Deserializer, Serialize,
};
use serde_json::{value::RawValue, Value};
use std::{collections::BTreeMap, fmt};

#[derive(Clone, Default, Serialize)]
#[serde(untagged)]
pub(crate) enum Exact {
    #[default]
    Null,
    Bool(bool),
    Text(String),
    Number(Box<RawValue>),
    Object(BTreeMap<String, Exact>),
    Array(Vec<Exact>),
    #[serde(skip)]
    Ambiguous,
}

impl Exact {
    fn ambiguous(&self) -> bool {
        match self {
            Self::Ambiguous => true,
            Self::Object(m) => m.values().any(Self::ambiguous),
            Self::Array(a) => a.iter().any(Self::ambiguous),
            _ => false,
        }
    }

    pub(crate) fn get(&self, key: &str) -> Option<&Self> {
        if let Self::Object(m) = self {
            m.get(key)
        } else {
            None
        }
    }

    pub(crate) fn at(&self, index: usize) -> Option<&Self> {
        if let Self::Array(a) = self {
            a.get(index)
        } else {
            None
        }
    }

    pub(crate) fn scalar(&self) -> Option<String> {
        match self {
            Self::Text(s) => Some(s.clone()),
            Self::Bool(b) => Some(b.to_string()),
            Self::Number(n) => Some(n.get().to_owned()),
            _ => None,
        }
    }
}

/// A forward-only cursor, independent of serde's lookahead. Skip quoted
/// strings (including escaped quotes and digits in Unicode escapes). Each
/// byte is visited at most once. This cursor never accepts JSON by itself.
struct Numbers<'a>(&'a [u8]);
impl Numbers<'_> {
    fn next(&mut self) -> Option<&[u8]> {
        while let Some((&c, tail)) = self.0.split_first() {
            match c {
                b'"' => {
                    self.0 = tail;
                    while let Some((&c, tail)) = self.0.split_first() {
                        self.0 = tail;
                        match c {
                            b'\\' => self.0 = tail.get(1..)?,
                            b'"' => break,
                            _ => {}
                        }
                    }
                }
                b'-' | b'0'..=b'9' => {
                    let len = self
                        .0
                        .iter()
                        .take_while(|b| matches!(b, b'0'..=b'9' | b'+' | b'-' | b'.' | b'E' | b'e'))
                        .count();
                    let (number, rest) = self.0.split_at(len);
                    self.0 = rest;
                    return Some(number);
                }
                _ => self.0 = tail,
            }
        }
        None
    }
    fn number<E: Error>(&mut self) -> Result<Exact, E> {
        let invalid = || E::custom("Invalid numeric token");
        let text = std::str::from_utf8(self.next().ok_or_else(invalid)?).map_err(|_| invalid())?;
        RawValue::from_string(text.to_owned())
            .map(Exact::Number)
            .map_err(|_| invalid())
    }
}

impl<'de> DeserializeSeed<'de> for &mut Numbers<'_> {
    type Value = Exact;
    fn deserialize<D: Deserializer<'de>>(self, d: D) -> Result<Exact, D::Error> {
        d.deserialize_any(self)
    }
}
impl<'de> Visitor<'de> for &mut Numbers<'_> {
    type Value = Exact;
    fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("JSON")
    }
    fn visit_unit<E>(self) -> Result<Exact, E> {
        Ok(Exact::Null)
    }
    fn visit_bool<E>(self, v: bool) -> Result<Exact, E> {
        Ok(Exact::Bool(v))
    }
    fn visit_str<E>(self, v: &str) -> Result<Exact, E> {
        Ok(Exact::Text(v.to_owned()))
    }
    fn visit_i64<E: Error>(self, _: i64) -> Result<Exact, E> {
        self.number()
    }
    fn visit_u64<E: Error>(self, _: u64) -> Result<Exact, E> {
        self.number()
    }
    fn visit_f64<E: Error>(self, _: f64) -> Result<Exact, E> {
        self.number()
    }

    fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> Result<Exact, M::Error> {
        let mut keys = BTreeMap::new();
        let mut ambiguous = false;
        while let Some(key) = map.next_key::<String>()? {
            let value = map.next_value_seed(&mut *self)?;
            ambiguous |=
                key.starts_with("$serde_json::private::") || keys.insert(key, value).is_some();
        }
        Ok(if ambiguous {
            Exact::Ambiguous
        } else {
            Exact::Object(keys)
        })
    }
    fn visit_seq<S: SeqAccess<'de>>(self, mut seq: S) -> Result<Exact, S::Error> {
        let mut items = Vec::new();
        while let Some(item) = seq.next_element_seed(&mut *self)? {
            items.push(item)
        }
        Ok(Exact::Array(items))
    }
}

fn read(bytes: &[u8]) -> serde_json::Result<Exact> {
    let mut de = serde_json::Deserializer::from_slice(bytes);
    let mut cursor = Numbers(bytes);
    let tree = (&mut cursor).deserialize(&mut de)?;
    de.end()?;
    if cursor.next().is_some() {
        return Err(serde_json::Error::custom("Unexpected numeric token"));
    }
    Ok(tree)
}

#[derive(Clone, Default)]
pub struct ToolArguments {
    value: Value,
    exact: Exact,
}

impl Serialize for ToolArguments {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        self.exact.serialize(serializer)
    }
}

impl ToolArguments {
    pub(crate) fn value(&self) -> &Value {
        &self.value
    }
    pub(crate) fn exact(&self) -> &Exact {
        &self.exact
    }
    pub(crate) fn digest(&self) -> std::io::Result<String> {
        use sha2::{Digest, Sha256};
        use std::fmt::Write as _;
        let mut hex = String::with_capacity(64);
        for byte in Sha256::digest(serde_json::to_vec(self)?) {
            write!(hex, "{byte:02x}").expect("writing to a string");
        }
        Ok(hex)
    }

    /// Tool schemas have an object root. Each property retains its full
    /// JSON declaration, including nested properties, unions and items.
    pub(crate) fn type_mismatch(&self, schema: &super::tools::ToolSchema) -> bool {
        fn mismatch(value: &Value, schema: &Value) -> bool {
            match value {
                Value::Number(_) => match schema.get("type") {
                    Some(Value::String(t)) => t == "string",
                    Some(Value::Array(types)) => {
                        types.iter().any(|t| t == "string")
                            && !types.iter().any(|t| t == "integer" || t == "number")
                    }
                    _ => false,
                },
                Value::Object(map) => schema
                    .get("properties")
                    .and_then(Value::as_object)
                    .is_some_and(|properties| {
                        map.iter()
                            .any(|(key, v)| properties.get(key).is_some_and(|s| mismatch(v, s)))
                    }),
                Value::Array(values) => match schema.get("items") {
                    Some(Value::Array(items)) => {
                        values.iter().zip(items).any(|(v, s)| mismatch(v, s))
                    }
                    Some(items) => values.iter().any(|v| mismatch(v, items)),
                    None => false,
                },
                _ => false,
            }
        }
        self.value.as_object().is_some_and(|map| {
            map.iter()
                .any(|(key, v)| schema.properties.get(key).is_some_and(|s| mismatch(v, s)))
        })
    }

    pub(crate) fn rewritten(&self) -> bool {
        match (serde_json::to_vec(self), serde_json::to_vec(&self.value)) {
            (Ok(exact), Ok(normal)) => exact != normal,
            _ => true,
        }
    }

    /// The scanner redacts strings only. Keep numeric tokens only at their
    /// original locations. Fail closed if a future scanner changes shape or
    /// replaces a number by another number without supplying its spelling.
    pub(crate) fn redacted(&self, value: Value) -> Option<Self> {
        fn replace(tree: &mut Exact, old: &Value, new: &Value) -> Option<()> {
            match (tree, old, new) {
                (slot, _, Value::String(s)) => *slot = Exact::Text(s.clone()),
                (Exact::Object(m), Value::Object(a), Value::Object(b)) if a.len() == b.len() => {
                    for (k, v) in m {
                        replace(v, a.get(k)?, b.get(k)?)?;
                    }
                }
                (Exact::Array(items), Value::Array(a), Value::Array(b)) if a.len() == b.len() => {
                    for (i, v) in items.iter_mut().enumerate() {
                        replace(v, a.get(i)?, b.get(i)?)?;
                    }
                }
                (_, a, b) if a == b => {}
                _ => return None,
            }
            Some(())
        }
        let mut exact = self.exact.clone();
        replace(&mut exact, &self.value, &value)?;
        Some(Self { value, exact })
    }
}

impl Exact {
    pub(crate) fn arguments(&self, value: Value) -> Option<ToolArguments> {
        let exact = match self.get("arguments") {
            Some(tree) => tree.clone(),
            None if value.is_null() => Self::Null,
            None => return None,
        };
        ToolArguments::bind(value, exact)
    }

    /// Internal tool calls (e.g. composition steps) have only generated
    /// Values. They cannot construct wire arguments or enter A2 admission.
    pub(crate) fn generated(value: &Value) -> serde_json::Result<Self> {
        let tree = read(&serde_json::to_vec(value)?)?;
        if tree.ambiguous() {
            return Err(serde_json::Error::custom("Invalid generated arguments"));
        }
        Ok(tree)
    }
}
impl ToolArguments {
    fn bind(value: Value, exact: Exact) -> Option<Self> {
        // Check the two decoders agree before exposing an immutable pair.
        let decoded = serde_json::from_slice::<Value>(&serde_json::to_vec(&exact).ok()?).ok()?;
        (decoded == value).then_some(Self { value, exact })
    }

    pub(crate) fn empty() -> Self {
        Self {
            value: Value::Object(Default::default()),
            exact: Exact::Object(Default::default()),
        }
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
            .is_none_or(|raw| read(raw.get().as_bytes()).is_ok_and(|c| !c.ambiguous()))
    })
}

pub(crate) type Item = Result<(Value, ToolArguments), Option<Value>>;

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
    if read(id.as_bytes()).ok()?.ambiguous() {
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
    fn item(bytes: &[u8], tree: Exact) -> serde_json::Result<Item> {
        if tree.ambiguous() {
            return Ok(Err(id(bytes)));
        }
        let value: Value = serde_json::from_slice(bytes)?;
        let arguments = match (
            value.get("params").and_then(|p| p.get("arguments")),
            tree.get("params").and_then(|p| p.get("arguments")),
        ) {
            (None, None) => ToolArguments::empty(),
            (Some(v), Some(t)) => ToolArguments::bind(v.clone(), t.clone()).ok_or_else(invalid)?,
            _ => return Err(invalid()),
        };
        Ok(Ok((value, arguments)))
    }
    fn invalid() -> serde_json::Error {
        serde_json::Error::custom("Invalid arguments")
    }
    match read(bytes)? {
        Exact::Array(trees) => {
            let mut raw = elements(bytes);
            let mut items = Vec::with_capacity(trees.len());
            for tree in trees {
                items.push(item(raw.next().ok_or_else(invalid)?, tree)?);
            }
            if !items.is_empty() && raw.next().is_some() {
                return Err(invalid());
            }
            Ok(Rpc::Batch(items))
        }
        tree => item(bytes, tree).map(Rpc::Single),
    }
}

pub(crate) fn rest<T: DeserializeOwned>(bytes: &[u8]) -> Result<Option<(T, Exact)>, Box<Response>> {
    let tree = read(bytes).map_err(|e| {
        (
            axum::http::StatusCode::BAD_REQUEST,
            format!("Failed to parse the request body as JSON: {e}"),
        )
            .into_response()
    })?;
    if tree.ambiguous() {
        return Ok(None);
    }
    Json::<T>::from_bytes(bytes)
        .map(|Json(t)| Some((t, tree)))
        .map_err(|error| Box::new(error.into_response()))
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn regression_strict_long_keys_escapes_and_depth() {
        let keys = (0..10000)
            .map(|i| format!(r#""k{i}":{i}"#))
            .collect::<Vec<_>>()
            .join(",");
        let key = r#"\u0061"#.repeat(20000);
        let raw = format!(r#"{{{keys},"{key}":1,"{}":2}}"#, "a".repeat(20000));
        assert!(read(raw.as_bytes()).unwrap().ambiguous());
        for n in [125, 126, 127, 128, 129] {
            let raw = format!("{}1e+2{}", "[".repeat(n), "]".repeat(n));
            assert_eq!(
                read(raw.as_bytes()).is_ok(),
                serde_json::from_str::<Value>(&raw).is_ok()
            );
        }
    }

    #[test]
    fn regression_strict_number_cursor_and_redaction() {
        let body = br#"{"id":34,"params":{"arguments":{"a":"123,\":-4,\u0034","z":[1e+2,-0]}}}"#;
        let Rpc::Single(Ok((_, args))) = rpc(body).unwrap() else {
            panic!("expected a call")
        };
        assert_eq!(
            serde_json::to_string(&args).unwrap(),
            r#"{"a":"123,\":-4,4","z":[1e+2,-0]}"#
        );
        let mut masked = args.value().clone();
        masked["z"][0] = Value::String("[REDACTED]".into());
        let next = args.redacted(masked).unwrap();
        assert!(!serde_json::to_string(&next).unwrap().contains("1e+2"));
        assert!(ToolArguments::bind(Value::Null, Exact::Bool(true)).is_none());
        assert!(args.redacted(Value::Null).is_none());
    }
}
