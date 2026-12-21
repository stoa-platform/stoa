"""Compare full and filtered MCP discovery using the same local workload."""

import argparse
import csv
import json
import math
import re
from pathlib import Path
from time import perf_counter_ns

if __package__:
    from . import server
else:
    import server

STOP_WORDS = frozenset("a an and are do for in is of on our show the to what which".split())

# Labels are used only for scoring. Neither discovery nor selection receives them.
CASES = {
    "billing_invoice": "What is the latest billing invoice number?",
    "billing_balance": "Show the open billing balance.",
    "billing_refunds": "How many billing refunds were processed?",
    "billing_tax": "Which tax percentage applies to billing?",
    "catalog_items": "How many catalog items are published?",
    "catalog_categories": "Show the catalog categories.",
    "catalog_versions": "Which versions are available in the catalog?",
    "catalog_owner": "Which team manages the catalog?",
    "subscriptions_plan": "Which plan covers our subscriptions?",
    "subscriptions_renewal": "When is the next renewal for subscriptions?",
    "subscriptions_seats": "How many seats are assigned across subscriptions?",
    "subscriptions_trials": "Count active trials for subscriptions.",
    "gateway_routes": "How many routes are configured on the gateway?",
    "gateway_health": "Check the status of the gateway.",
    "gateway_region": "Which region hosts the gateway?",
    "gateway_timeout": "Show the gateway timeout in seconds.",
    "observability_latency": "What is the median latency in observability?",
    "observability_errors": "How many errors appear in observability logs?",
    "observability_traces": "Count sampled traces in observability.",
    "observability_alerts": "Which observability alerts are open?",
    "tenants_quota": "What is the daily quota for tenants?",
    "tenants_members": "Count active members for tenants.",
    "tenants_locale": "Which locale is the default for tenants?",
    "tenants_status": "Check the provisioning status of tenants.",
    "policies_limits": "What limits do policies set per minute?",
    "policies_retention": "What is the log retention period in our policies?",
    "policies_origins": "How many origins do policies allow?",
    "policies_audits": "How many audits of policies are complete?",
    "tokens_expiry": "Show the default expiry for tokens.",
    "tokens_issuance": "How many tokens were issued today?",
    "tokens_scopes": "Which scopes are available for tokens?",
    "tokens_usage": "Count requests using tokens today.",
}


def encode(message: dict) -> bytes:
    return json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", text.lower())) - STOP_WORDS


def gateway(request, size):
    """Filter the discovery response before it crosses the client boundary."""
    reply = server.handle(request)
    if request["method"] == "tools/list" and "result" in reply:
        query = words(request["params"]["_meta"]["query"])
        tools = reply["result"]["tools"]
        tools.sort(key=lambda tool: len(query & words(tool["description"])), reverse=True)
        reply["result"]["tools"] = tools[:size]
    return reply


def step(endpoint, prompt, expected):
    payload_bytes = 0

    def exchange(request_id, method, params):
        nonlocal payload_bytes
        request = encode({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        response = encode(endpoint(json.loads(request)))
        payload_bytes += len(request) + len(response)
        return json.loads(response)

    start = perf_counter_ns()
    discovery = exchange(1, "tools/list", {"_meta": {"query": prompt}})
    tools = discovery.get("result", {}).get("tools", [])
    selected = ""
    error = True
    if tools:
        query = words(prompt)
        selected = max((tool["name"] for tool in tools), key=lambda name: len(query & words(name)))
        call = exchange(2, "tools/call", {"name": selected, "arguments": {"tenant": "sample"}})
        error = "error" in call or call["result"].get("isError", False)
    elapsed = perf_counter_ns() - start
    return {
        "prompt": prompt,
        "expected": expected,
        "selected": selected,
        "tool_count": len(tools),
        "correct": selected == expected,
        "error": error,
        "latency_ms": elapsed / 1_000_000,
        "payload_bytes": payload_bytes,
    }


def summarize(rows):
    times = sorted(row["latency_ms"] for row in rows)
    count = len(times)
    return {
        "steps": count,
        "accuracy": sum(row["correct"] for row in rows) / count,
        "p50_ms": times[math.ceil(0.50 * count) - 1],
        "p95_ms": times[math.ceil(0.95 * count) - 1],
        "error_rate": sum(row["error"] for row in rows) / count,
        "total_payload_bytes": sum(row["payload_bytes"] for row in rows),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=1, help="Passes over all 32 prompts")
    parser.add_argument(
        "--gateway-size", type=int, default=4, choices=range(1, len(server.TOOLS) + 1)
    )
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("--iterations must be positive")

    modes = {
        "direct": server.handle,
        "gateway": lambda request: gateway(request, args.gateway_size),
    }
    rows = []
    for iteration in range(1, args.iterations + 1):
        for expected, prompt in CASES.items():
            for mode, endpoint in modes.items():
                sample = step(endpoint, prompt, expected)
                rows.append({"mode": mode, "iteration": iteration, **sample})
    summary = {mode: summarize([row for row in rows if row["mode"] == mode]) for mode in modes}

    args.output_dir.mkdir(parents=True, exist_ok=True)
    with (args.output_dir / "results.json").open("w", encoding="utf-8") as stream:
        json.dump({"summary": summary, "rows": rows}, stream, indent=2)
    with (args.output_dir / "results.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
