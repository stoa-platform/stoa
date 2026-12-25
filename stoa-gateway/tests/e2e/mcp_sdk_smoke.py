#!/usr/bin/env python3
"""Reference-client smoke against a running STOA Gateway (CAB-2115).

Drives the *official* Python MCP SDK (`mcp>=1.0`), which uses the same
Pydantic-strict schema family that powers Anthropic's Toolbox — i.e. the
validator that rejected the connector in CAB-2112 with

    ValidationError: capabilities.experimental.transports
    Input should be a valid dictionary [type=dict_type]

If any of the past three regressions (CAB-2106 Accept / CAB-2109
public_methods / CAB-2112 initialize shape) had been re-introduced, this
script would have failed before we shipped them to prod.

## Exit codes

- ``0``  every stage green.
- ``1``  a stage failed — prints the underlying error, the full response
         body, and the stage index so CI logs remain diagnosable.

## Stages

1. Streamable-HTTP transport is used by ``claude.ai``'s Anthropic backend
   and by Claude Code with ``--transport http``.
2. Each discovery / metadata method in the MCP 2025-11-25 capability set
   is round-tripped against the server. Unexpected shape anywhere → SDK
   Pydantic error → test failure.
3. ``tools/list`` must return at least the built-in ``stoa_*`` tools; a
   zero-length list signals a tool registry or boot regression.

## Usage

    STOA_GATEWAY_URL=http://127.0.0.1:8080/mcp/sse  # pre-merge default
    STOA_GATEWAY_URL=https://mcp.gostoa.dev/mcp/sse # post-deploy probe
    python mcp_sdk_smoke.py

``STOA_GATEWAY_BEARER`` (optional) is attached as ``Authorization: Bearer``.
Without it, the gateway is expected to refuse ``initialize`` with the 401 OAuth
challenge, and the run stops there. A gateway that opted in to the anonymous
handshake (``STOA_MCP_ANONYMOUS_HANDSHAKE``) goes on to ``initialize`` / ``ping``.
"""

from __future__ import annotations

import asyncio
import os
import sys
import traceback
from dataclasses import dataclass, field
from typing import Any

import httpx2

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


DEFAULT_URL = "http://127.0.0.1:8080/mcp/sse"


@dataclass
class StageResult:
    name: str
    ok: bool
    detail: str = ""
    data: Any = field(default=None, repr=False)


async def auth_challenge(client: httpx2.AsyncClient, url: str) -> StageResult | None:
    """Check the refusal of an ``initialize`` sent without a token.

    Returns ``None`` when the gateway answers anything other than 401.
    """
    response = await client.post(
        url,
        headers={"Accept": "application/json, text/event-stream"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "stoa-sdk-smoke", "version": "1"},
            },
        },
    )
    if response.status_code != 401:
        return None
    challenge = response.headers.get("www-authenticate", "")
    ok = challenge.startswith("Bearer") and "resource_metadata=" in challenge
    detail = f"401 without a token, WWW-Authenticate: {challenge or 'missing'}"
    return StageResult("initialize:auth-challenge", ok, detail)


async def run_smoke(
    url: str, bearer: str | None, call_tool: bool
) -> list[StageResult]:
    """Execute every stage and return their results. Never raises."""
    results: list[StageResult] = []
    headers = {"Authorization": f"Bearer {bearer}"} if bearer else None

    try:
        # SDK MCP 2.x : `streamable_http_client` ne prend plus `headers`. On lui
        # passe un client HTTP pré-configuré — et c'est `httpx2`, pas `httpx` :
        # le SDK 2.0 dépend d'un paquet distinct (httpx n'est même pas installé).
        # PROPRIÉTÉ DU CLIENT : la source du SDK est explicite —
        #   « Only manage client lifecycle if we created it »
        # donc un client fourni par l'appelant doit être fermé PAR l'appelant.
        # D'où le `async with` ci-dessous ; l'omettre fuirait des connexions à
        # chaque exécution.
        async with httpx2.AsyncClient(headers=headers) as http_client:
            if bearer is None:
                refused = await auth_challenge(http_client, url)
                if refused is not None:
                    return [refused]

            # 2.x ne rend que DEUX flux : `get_session_id` a disparu du tuple
            # (la 1.x en rendait trois). Il n'était lié nulle part ailleurs ici.
            async with streamable_http_client(url, http_client=http_client) as (
                read_stream,
                write_stream,
            ):
                async with ClientSession(read_stream, write_stream) as session:
                    # 1. initialize — locks CAB-2112 (experimental shape) + CAB-2106 (Accept).
                    init = await session.initialize()
                    results.append(
                        StageResult(
                            "initialize",
                            True,
                            f"protocol={init.protocol_version} "
                            f"server={init.server_info.name}/{init.server_info.version}",
                            init,
                        )
                    )

                    # Without a bearer, `ping` is only open with the anonymous handshake.
                    ping = await session.send_ping()
                    results.append(StageResult("ping", True, str(ping), ping))

                    # 2. Discovery surface — CAB-2121 gated these behind Bearer.
                    #    Without a bearer, record an AUTH_SKIP so post-deploy cron
                    #    without a CI secret doesn't flap. The local pre-merge
                    #    harness uses a signed token and a loopback OIDC peer.
                    if bearer is None:
                        results.append(
                            StageResult(
                                "discovery",
                                True,
                                "AUTH_SKIP: set STOA_GATEWAY_BEARER to exercise "
                                "tools/list, resources/list, prompts/list, logging/setLevel",
                            )
                        )
                    else:
                        tools = await session.list_tools()
                        results.append(
                            StageResult(
                                "tools/list",
                                len(tools.tools) > 0,
                                f"{len(tools.tools)} tools",
                                tools,
                            )
                        )

                        resources = await session.list_resources()
                        results.append(
                            StageResult(
                                "resources/list",
                                True,
                                f"{len(resources.resources)} resources",
                                resources,
                            )
                        )

                        templates = await session.list_resource_templates()
                        results.append(
                            StageResult(
                                "resources/templates/list",
                                True,
                                f"{len(templates.resource_templates)} templates",
                                templates,
                            )
                        )

                        prompts = await session.list_prompts()
                        results.append(
                            StageResult(
                                "prompts/list",
                                True,
                                f"{len(prompts.prompts)} prompts",
                                prompts,
                            )
                        )

                        logging_result = await session.set_logging_level("info")
                        results.append(
                            StageResult(
                                "logging/setLevel",
                                True,
                                "level=info accepted",
                                logging_result,
                            )
                        )

                    # 3. Read the gateway tool catalog with the caller's permissions.
                    if call_tool and bearer is not None:
                        catalog = await session.call_tool(
                            "stoa_tools", arguments={"action": "list"}
                        )
                        results.append(
                            StageResult(
                                "tools/call:stoa_tools",
                                not catalog.is_error,
                                "ok" if not catalog.is_error else "tool returned isError",
                                catalog,
                            )
                        )

    except Exception as exc:  # noqa: BLE001
        results.append(
            StageResult(
                "transport-or-handshake",
                False,
                f"{type(exc).__name__}: {exc}",
                traceback.format_exc(),
            )
        )

    return results


def _format(results: list[StageResult]) -> tuple[bool, str]:
    lines = []
    ok = all(r.ok for r in results) and bool(results)
    for r in results:
        icon = "✓" if r.ok else "✗"
        lines.append(f"  {icon} {r.name}: {r.detail}")
    return ok, "\n".join(lines)


async def _amain() -> int:
    url = os.environ.get("STOA_GATEWAY_URL", DEFAULT_URL)
    bearer = os.environ.get("STOA_GATEWAY_BEARER") or None
    call_tool = os.environ.get("STOA_SMOKE_CALL_TOOL", "1") != "0"

    print(f"MCP SDK smoke → {url}  (bearer={'yes' if bearer else 'no'})")

    results = await run_smoke(url, bearer, call_tool=call_tool)

    ok, body = _format(results)
    print(body)
    if ok:
        print(f"MCP SDK smoke PASS ({len(results)} stages)")
        return 0

    # Verbose failure report — include the traceback we captured plus every
    # stage that returned ok=False so CI logs explain *why*.
    print("\nMCP SDK smoke FAIL")
    for r in results:
        if not r.ok:
            print(f"\n--- {r.name} ---")
            print(r.detail)
            if r.data and isinstance(r.data, str):
                print(r.data)
    return 1


def main() -> None:
    rc = asyncio.run(_amain())
    sys.exit(rc)


if __name__ == "__main__":
    main()
