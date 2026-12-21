"""In-process JSON-RPC endpoint for read-only MCP benchmark fixtures."""

import json

# Each entry supplies the discovery text and the corresponding synthetic reading.
TOOLS = {
    "billing_invoice": ("Show the latest billing invoice number.", "INV-104"),
    "billing_balance": ("Read the open billing balance in cents.", 7400),
    "billing_refunds": ("Count processed billing refunds.", 2),
    "billing_tax": ("Read the billing tax percentage.", 8),
    "catalog_items": ("Count published catalog items.", 42),
    "catalog_categories": ("List catalog categories.", ["storage", "compute"]),
    "catalog_versions": ("List available catalog versions.", ["v1", "v2"]),
    "catalog_owner": ("Identify the catalog owner team.", "platform"),
    "subscriptions_plan": ("Read the current plan for subscriptions.", "standard"),
    "subscriptions_renewal": ("Find the next renewal date for subscriptions.", "2030-01-01"),
    "subscriptions_seats": ("Count assigned seats across subscriptions.", 18),
    "subscriptions_trials": ("Count active trials across subscriptions.", 3),
    "gateway_routes": ("Count configured gateway routes.", 12),
    "gateway_health": ("Check gateway health status.", "healthy"),
    "gateway_region": ("Locate the gateway deployment region.", "west"),
    "gateway_timeout": ("Read the gateway request timeout in seconds.", 30),
    "observability_latency": (
        "Read median request latency in milliseconds from observability.",
        25,
    ),
    "observability_errors": ("Count recent errors in observability logs.", 4),
    "observability_traces": ("Count sampled traces in observability.", 120),
    "observability_alerts": ("List open observability alerts.", ["slow response"]),
    "tenants_quota": ("Read the daily request quota for tenants.", 5000),
    "tenants_members": ("Count active members for tenants.", 20),
    "tenants_locale": ("Read the default locale for tenants.", "en"),
    "tenants_status": ("Check provisioning status for tenants.", "ready"),
    "policies_limits": ("List request limits per minute from policies.", [60, 120]),
    "policies_retention": ("Read log retention days from policies.", 14),
    "policies_origins": ("Count allowed origins in policies.", 3),
    "policies_audits": ("Count completed audits of policies.", 7),
    "tokens_expiry": ("Read the default expiry in minutes for tokens.", 45),
    "tokens_issuance": ("Count tokens issued today.", 26),
    "tokens_scopes": ("List available scopes for tokens.", ["read", "report"]),
    "tokens_usage": ("Count requests using tokens today.", 210),
}


def handle(request: dict) -> dict:
    """Process one decoded tools/list or tools/call request."""
    reply = {"jsonrpc": "2.0", "id": request.get("id") if isinstance(request, dict) else None}

    def error(code, message):
        return {**reply, "error": {"code": code, "message": message}}

    if (
        not isinstance(request, dict)
        or request.get("jsonrpc") != "2.0"
        or not isinstance(request.get("method"), str)
    ):
        return error(-32600, "Invalid request")
    params = request.get("params", {})
    if not isinstance(params, dict):
        return error(-32602, "Expected named parameters")
    if request["method"] == "tools/list":
        tools = [
            {
                "name": name,
                "description": description,
                "inputSchema": {
                    "type": "object",
                    "properties": {"tenant": {"type": "string", "minLength": 1}},
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True},
            }
            for name, (description, _) in TOOLS.items()
        ]
        return {**reply, "result": {"tools": tools}}
    if request["method"] != "tools/call":
        return error(-32601, "Method not found")
    name = params.get("name")
    args = params.get("arguments", {})
    if not isinstance(name, str) or name not in TOOLS:
        return error(-32602, "Unknown tool")
    if not isinstance(args, dict) or args.keys() - {"tenant"}:
        return error(-32602, "Invalid arguments")
    tenant = args.get("tenant", "sample")
    if not isinstance(tenant, str) or not tenant:
        return error(-32602, "Expected a nonempty tenant name")
    text = json.dumps({"tenant": tenant, name: TOOLS[name][1]}, separators=(",", ":"))
    return {**reply, "result": {"content": [{"type": "text", "text": text}], "isError": False}}
