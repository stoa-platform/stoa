# Federated MCP tools

A `ToolSet` connects the gateway to an upstream MCP server and publishes its tools to
the tenant of its namespace. This page describes how the gateway reads upstream
responses, tool hints and tool errors, and which tools a caller can list.

## Upstream responses

The gateway sends `Accept: application/json, text/event-stream` with `initialize`,
`tools/list` and `tools/call`, and reads either format. In an event stream it skips
notifications, server requests and unrelated events, and stops at the response to its
request. The `timeoutSeconds` of the `ToolSet` covers the whole stream, and a stream is
limited to 16 MiB. An event that is not a well-formed JSON-RPC response, or that the end
of the stream cuts off, is not used as the response.

The gateway does not support MCP sessions: it does not send the `Mcp-Session-Id` that an
upstream returns. The upstream must run in stateless mode. FastAPI `app.mcp()` is
stateless. FastMCP in the MCP Python SDK opens sessions by default and needs
`stateless_http=True`.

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

A result that comes from a fallback tool is never cached, whatever the hints of the primary
tool, because the fallback has its own authorization.

## Tool errors

A result with `isError: true` keeps its content and `isError` on `POST /mcp` and
`/mcp/tools/call`. It is not cached and does not count as a circuit breaker failure. A
composed tool stops at the first step that returns one.

## Tool listings

`tools/list`, `resources/list`, `resources/read`, their REST equivalents and the
`stoa_tools` catalog filter tools with the checks on the caller that need no call
arguments. This applies to built-in, contract and federated tools. A listing applies:

- the signed tool permissions, and the tenant and sub-account allowlists;
- the administrative checks and the authorization policy;
- the checks on the caller that a tool makes when it runs. `stoa_platform_health` and the
  `stoa_cache_*` tools need the `cpi-admin` role. A composed tool needs the checks of all
  its steps to pass.

The limits are not the same for the methods and for the `stoa_tools` tool:

- `tools/list`, `resources/list` and `resources/read` write no call decision record and
  spend no tool budget. On the MCP REST routes, with user quotas enabled, each
  authenticated request counts toward the user's quota, listings included. On `POST /mcp`,
  `POST /mcp/sse` and `/mcp/ws` only `tools/call` counts, so these methods are free there.
- `stoa_tools` runs through `tools/call`. It counts toward every limit and writes a
  decision record, like any other tool.

The user quota is counted per JWT `sub`: sub-accounts whose tokens carry the same `sub`
share it. A separate rate limit applies to `tools/call` on every transport. It is counted
per tenant, or per tenant and sub-account for a federated caller. See
[Rate limits and quotas on MCP tool calls](../README.md#rate-limits-and-quotas-on-mcp-tool-calls).

A listing does not guarantee that a call will succeed:

- Tools that need human approval stay listed.
- Argument checks, tool rate limits, budgets, guardrails and open circuits apply only to
  the call. So do refusals by the Control Plane or by the backend of a tool.
- Tools that the gateway relays to the Control Plane stay listed when the Control Plane
  itself asks for the list, although it cannot call them through the gateway.
- A listing has no source rights evidence, so a tool that a custom policy allows only with
  `input.source_rights` is hidden by default. `input.listing` is true for a listing and
  absent for a call. Use it to keep such a tool visible; the call still needs the evidence:

```rego
allow if {
	input.listing
	input.tool_name == "fetch_page"
	"stoa:read" in input.scopes
}
```
