# Local MCP discovery benchmark

Run from the repository root with Python 3.11 or later. The server, simulated
gateway and client run in one process using only the standard library. The
benchmark opens no sockets and needs no running services.

```sh
python3 -m unittest discover -s benchmarks/mcp -p 'test_*.py'
python3 benchmarks/mcp/runner.py --iterations 10 --gateway-size 4 --output-dir benchmarks/mcp/results
```

Each iteration runs 32 fixed prompts in both modes, giving 640 rows for the
example above. `--iterations` defaults to 1 and must be positive. The gateway
returns 4 tools by default and accepts sizes from 1 through 31.

The runner creates the required output directory and overwrites `results.json`
and `results.csv` there. JSON contains a per-mode `summary` and raw `rows`. CSV
contains the same rows in execution order. The runner also prints the summary
as JSON. Each row records the mode, iteration, prompt, expected and selected
names, number of visible tools, correctness, error flag, latency and byte count.

## Workload

`server.handle(request)` accepts a decoded JSON-RPC 2.0 request and returns
a response dictionary. The catalog has four read-only tools each for billing,
catalog, subscriptions, gateway, observability, tenants, policies and tokens.
Calls return synthetic data for the supplied tenant.

For each prompt, the runner sends a fresh `tools/list` request with the prompt
in `params._meta.query`, selects a tool and sends `tools/call` for tenant
`sample`. It runs the direct step first and the gateway step second.

- `direct` returns all 32 schemas in catalog order on every step.
- `gateway` ranks descriptions by the number of distinct words shared with
  the prompt and returns the first `--gateway-size` schemas in ranked order.
  Equal scores preserve catalog order.

Both modes select the visible tool whose **name** shares the most distinct
words with the prompt. Scoring uses lowercase English letter sequences and
ignores the common words in `runner.STOP_WORDS`. Ties go to the first visible
tool, so ranking can change accuracy even if both lists contain the intended
tool. Expected names in `runner.CASES` are used only for scoring the result.
These measurements describe this local selector and simulated gateway.
They do not estimate language model accuracy or deployed service latency.

## Metrics

Each summary covers all steps in one mode, including failures.

| Field | Definition |
| --- | --- |
| `steps` | Number of prompts attempted across all iterations. |
| `accuracy` | Fraction of steps where the selected name equals the expected name, independent of call success. |
| `p50_ms`, `p95_ms` | Nearest-rank latency in milliseconds. Sort the times and take the one-based rank `ceil(p × steps)` for p equal to 0.50 or 0.95. |
| `error_rate` | Fraction of steps with a JSON-RPC error, an empty discovery result or a tool response marked `isError`. A successful call to the wrong tool counts only as a selection miss. |
| `total_payload_bytes` | Sum of compact UTF-8 JSON request and response sizes for discovery and any call, measured at the client boundary. Includes envelopes and query text. Excludes internal gateway objects and exported files. |

The monotonic timer covers JSON encoding and decoding, discovery, filtering,
selection and invocation. It excludes scoring and file output. Prompt order,
selections and byte counts repeat for a fixed configuration. Timings vary with
the machine and system load.
