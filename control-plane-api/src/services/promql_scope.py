"""Limit a PromQL query to one tenant.

The query is split into tokens, and every series selector gets a ``tenant_id``
matcher. Matchers are combined with AND, so a matcher in the query itself can
only narrow the result. Anything outside the known syntax is refused.

The repeats are possessive (``*+``): they never give characters back, so the time
grows with the length of the query only.
"""

import re

_STRING = r'"(?:\\.|[^"\\])*+"|\'(?:\\.|[^\'\\])*+\'|`[^`]*+`'
_MATCHER = rf"[a-zA-Z_]\w*+\s*+(?:=~|!~|!=|=)\s*+(?:{_STRING})"
_TOKEN = re.compile(
    rf"""
    (?P<skip>
        {_STRING}
        | \b(?i:by|without|on|ignoring|group_left|group_right)\s*+\([\w\s,]*+\)  # label lists
        | \[[\w\s:]*+\]                                                        # ranges
        | (?:\d|\.\d)[\w.]*+                                                   # numbers and durations
        | == | != | <= | >= | [-+*/%^(),<>@\s]
    )
    | (?P<name>[a-zA-Z_:][\w:]*+)?\s*+\{{\s*+(?P<matchers>(?:{_MATCHER}\s*+(?:,\s*+{_MATCHER}\s*+)*+,?)?)\s*+\}}
    | (?P<word>[a-zA-Z_:][\w:]*+)
    """,
    re.VERBOSE | re.DOTALL,
)
_KEYWORDS = {"and", "or", "unless", "bool", "offset", "atan2", "group_left", "group_right", "inf", "nan"}
_CALL = re.compile(r"\s*+(?:\(|(?:by|without)\s*+\()", re.IGNORECASE)


def scope_to_tenant(promql: str, tenant_id: str) -> str:
    """Return the query with a tenant matcher on every selector, or raise ValueError if it is not understood."""
    value = tenant_id.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    tenant = f'tenant_id="{value}"'
    parts: list[str] = []
    position = 0
    while position < len(promql):
        token = _TOKEN.match(promql, position)
        if token is None:
            raise ValueError(f"Unsupported PromQL syntax at position {position}")
        position = token.end()
        if token["matchers"] is not None:
            matchers = token["matchers"].rstrip().removesuffix(",")
            parts.append(f"{token['name'] or ''}{{{matchers + ', ' if matchers else ''}{tenant}}}")
        elif token["word"] and token["word"].lower() not in _KEYWORDS and not _CALL.match(promql, position):
            parts.append(f"{token['word']}{{{tenant}}}")
        else:
            parts.append(token[0])
    return "".join(parts)
