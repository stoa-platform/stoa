# Binding an MCP authorization to a tool call

## Issuer contract

Resolve the tool alias before issuing a token. Include the canonical tool name
and the argument digest in **one** entry of the JWT `authorization_details`
array. For example, the following entry authorizes `{"amount":100.00}`.

```json
{
  "type": "mcp_tool_call",
  "tool": "payments_quote",
  "args_sha256": "cb5c211d8c627435056670e8e945d95601ef698f62564ccae72906bd758e88f4"
}
```

Set `require_authorization_details` on tools that require this binding.
A matching entry is also required when an optional tool receives a token
containing an MCP call authorization. A missing claim and an explicit
`null` differ. The latter is malformed. Permissions, policy, step-up,
human approval and idempotency remain independent. A quote may be reused
unless a separate usage rule prevents it.

1. Agree on the exact JSON arguments the client will send. Apply the same
   PII masking as the gateway. Hash the effective arguments before path or
   query extraction. Exclude the envelope, tool name and idempotency key.
2. Keep every numeric token byte for byte, including the sign of zero,
   trailing zeros, exponent case, sign and leading exponent zeros. A parser
   that converts through a floating-point number loses this information.
   For example, `1`, `1.0`, `1e0` and `1E+00` all have distinct digests.
3. Decode JSON strings and keys, then use the compact serde_json escaping
   convention. Escape quote and backslash as `\"` and `\\`. Use `\b`, `\t`,
   `\n`, `\f` and `\r` for their control characters and lowercase `\u00xx`
   for the other U+0000 through U+001F characters. Leave slash and other
   Unicode characters unescaped. For example, `"\u00e9"` becomes `"é"`.
   Do not normalize Unicode.
4. Sort decoded object keys by Unicode code point at every depth, including
   objects inside arrays. Preserve array order. Encode compact UTF-8 JSON
   without whitespace outside strings, BOM or final newline. Compute SHA-256
   and encode all 32 bytes as 64 lowercase hexadecimal digits.

Omitting `arguments` binds `null` on both REST routes and A2A. It binds
`{}` on JSON-RPC `tools/call` over `/mcp`, `/mcp/sse` and WebSocket.
Explicit `null` always binds `null`. Send an explicit object to use a
single digest across transports.

### Test vectors

The left column contains the exact bytes to hash. To check a vector, run
`printf '%s' '{"amount":100.00}' | shasum -a 256`.

| Compact UTF-8 JSON | `args_sha256` |
| --- | --- |
| `{"amount":1e2}` | `c690f8676163df1116e5e197db2103b78f473c5b15b933c412d708ea0be0a77d` |
| `{"amount":1e+2}` | `b4dbbf856d0454639feb0dd67d057831bd0ace1a5053ec17b1c3b3e2b4073891` |
| `{"amount":100.00}` | `cb5c211d8c627435056670e8e945d95601ef698f62564ccae72906bd758e88f4` |
| `{"amount":100.0}` | `71c808f75582b17e6994b9f68ed2cc4217f8b13f1e9f495db3fe28e61f3168a1` |
| `{"amount":-0}` | `e777cd62f2e79273c696585cd243a2b9b145aa635b0f665011fe46928fae9e23` |
| `{"amount":18446744073709551616}` | `0c167907ecb03227526042bf83549a6608493f9d786dc9dc31bc32640ff9ffcd` |
| `{"amount":18446744073709551617}` | `7c370157fa61cabedcdc1fcb153f1a79a21a864a10ffb1a51764528f4da8c30a` |
| `{"items":[{"a":1.0,"z":"é"}],"recipient":"Alice"}` | `1fe2acd91a92281e0750262daea40c79edc8ec751fbc76c80ca8200f4231b9ef` |
| `{}` | `44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a` |
| `null` | `74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b` |

## Input checks

The gateway checks the entire call body, including unknown fields and
approval replies on `/mcp/v1/tools/invoke`. Each object must have unique
decoded keys. For example, `"a"` and `"\u0061"` conflict even with equal
values. Keys beginning with `$serde_json::private::` are reserved. These
checks cover nested objects and arrays. In a valid batch only the ambiguous
element fails. A repeated or ambiguous JSON-RPC ID yields a null response
ID. Otherwise a supplied ID is preserved. Authentication takes precedence
over reporting duplicates.

The JWT validator applies the same checks to the raw `authorization_details`
claim, including all entries and the second decoding for the A1 challenge.
A repeated claim also fails. This applies to every route using that validator.
Other claims keep their existing decoding rules. For example,
`resource_access` remains a map that can collapse duplicate keys.

After permissions, policy and step-up, the gateway checks each present
property and follows nested `properties` and array `items`. A number fails
when the declaration includes `string` but neither `number` nor `integer`.
For example, `["string","null"]` rejects a number and `["string","integer"]`
passes this check, even for a fractional number. This limited check ignores
missing properties, unrelated type mismatches, `$ref`, `anyOf`, `oneOf` and
`allOf`. It applies to every tool, including optional tools and fallback
targets, before replay, reservation or approval for that target.

Dynamic HTTP tools preserve numerical spelling in JSON bodies, scalar query
values and path parameters. The approval preview uses the same spelling
within its 320-byte argument limit. The semantic cache and idempotency store
distinguish different spellings. A tool accepting only a decoded JSON value
(including native, composed, federated and proxy tools) refuses an applicable
MCP authorization if serializing the value would rewrite a number. A fallback
must pass its own checks with the same effective arguments and authorization
for its own canonical name. Approval of the primary never grants fallback
approval. Normal JSON size, depth and number-range limits still apply.
For example, `1e400` fails during parsing.

## Errors

| Condition | REST HTTP | Single POST /mcp HTTP | JSON-RPC code | Reason |
| --- | --- | --- | --- | --- |
| Duplicate or reserved body key | 400 | 200 | -32600 | `duplicate_json_key` |
| Duplicate or reserved authorization key | 401 | 401 | -32001 | `invalid_token` |
| Number under a string declaration | 400 | 200 | -32602 | `argument_type_mismatch` |
| Required binding missing, mismatched or lossy | 403 | 200 | -32001 | `authorization_details_mismatch` |
| Retained key with a different digest | 409 | 200 | -32009 | `idempotency_key_conflict` |

For the two new input errors, JSON-RPC `error.data` contains `httpStatus`
400 and `reason`, plus `decision_id` when journaled. Authentication and
binding failures retain their existing response formats. The table gives
their journal reasons. An ambiguous body uses the default digest of `null`
and an empty tool name. Earlier admission denials use the arguments available
at that point. After masking, decisions use the masked arguments. Journal
capacity and refusal budgets still apply.

## Breaking changes and rollout

- Remove duplicate and reserved keys from clients and issuers. REST
  duplicates of `name` or `arguments` now return 400 instead of 422.
  Send strings for string properties, including path parameters.
- Update issuers and client serializers together. The gateway accepts only
  the exact digest. A token signed for a rewritten number fails when the
  client sends a different spelling. Check downstream parsers for changes
  such as receiving `100.00` where they previously received `100.0`.
- Drain keyed calls before switching and avoid mixing gateway versions.
  Check the [configured retention](mcp-idempotency.md), 24 hours by default
  and up to 30 days. An old PostgreSQL entry for `100.00` may contain the
  digest of `100.0`. Replaying the original literal with a valid new
  authorization returns 409 while that entry is retained. The gateway
  does not execute the call again. **Do not retry automatically with a
  new key.** Reconcile the original outcome first to prevent double effects.
  Memory entries disappear on restart.
- Journal readers should accept `schema_version` 1 and 2. Version 1 records
  keep their original digests and signatures. Version 2 marks the exact
  literal convention. Verify each stored record as written. Never recompute
  a historical digest using the new rule.
