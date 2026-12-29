# Federated MCP tools

A `ToolSet` connects the gateway to an upstream MCP server and publishes its tools to
the tenant of its namespace. This page describes how the gateway reads upstream
responses, tool hints and tool errors, and which tools a caller can list.

## Upstream responses

The gateway sends `Accept: application/json, text/event-stream` with `initialize`,
`tools/list` and `tools/call`, and reads either format. In an event stream it skips
notifications, server requests and unrelated events, and stops at the response to its
request. The `timeoutSeconds` of the `ToolSet` covers the whole stream, and a stream is
limited to 16 MiB. The upstream must accept requests without an `Mcp-Session-Id` header.

## Tool hints and required scopes

Hints have the defaults of the MCP specification: `readOnlyHint` is false and
`destructiveHint` is true when absent. The gateway publishes only the hints that the
upstream declares.

| Upstream hints | Action | Scope with the default policy | Cached |
| --- | --- | --- | --- |
| `readOnlyHint: true` | `Read` | `stoa:read` or `stoa:execute` | Yes, 60 seconds per tenant and arguments |
| `readOnlyHint` false or absent, `destructiveHint: false` | `Create` | `stoa:write` | No |
| `destructiveHint` true or absent, without `readOnlyHint: true` | `Delete` | `stoa:write` | No |
| `readOnlyHint: true` and `destructiveHint: true` | `Delete` | `stoa:write` | No |

`destructiveHint: false` describes a tool that only adds data. It is still a write, and
the default policy requires `stoa:write` for every write, so it does not qualify for
`stoa:read`. A custom policy (`STOA_POLICY_PATH`) can tell the two apart: `input.action`
is `Create` for an additive tool and `Delete` for the others.

### Migrating unannotated tools

Earlier versions handled a tool without hints as a read: `stoa:read` was enough, the
tool was published with `readOnlyHint: true` and its results were cached. Callers with
only `stoa:read` or `stoa:execute`, such as the `viewer` role, now lose access to these
tools, in calls and in listings. For each tool, choose one of these:

- If it only reads data, declare `readOnlyHint: true` on the upstream server. With the
  MCP Python SDK: `@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))`. The gateway
  reads hints when it processes the `ToolSet`, so restart it after changing them.
- If it changes data, grant `stoa:write` to the callers that need it. The
  `tenant-admin` and `devops` roles already include it.

A custom policy that matches `input.action == "Read"` for these tools needs the same review.

## Tool errors

A result with `isError: true` keeps its content and `isError` on `POST /mcp` and
`/mcp/tools/call`. It is not cached and does not count as a circuit breaker failure. A
composed tool stops at the first step that returns one.

## Tool listings

`tools/list`, `resources/list`, `resources/read` and their REST equivalents show the
tools that the caller may call, for built-in, contract and federated tools alike. They
apply the signed tool permissions, the tenant and sub-account allowlists, the
administrative checks and the authorization policy. A listing writes no decision record
and uses no rate limit or budget.

- Tools that need human approval stay listed.
- When source rights evidence is configured and the policy uses `input.source_rights`,
  the decision depends on the call. Tools that this policy refuses stay listed, and the
  call is still checked.
