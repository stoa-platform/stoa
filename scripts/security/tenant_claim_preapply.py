#!/usr/bin/env python3
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Inspect tenant claim prerequisites with a pre-issued bearer token on stdin."""

import argparse
import json
import re
import sys
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlsplit


class GroupAssignment(ValueError):
    """A group carries the tenant attribute."""


def check_profile(profile):
    attributes = profile.get("attributes") if isinstance(profile, dict) else None
    if not isinstance(attributes, list) or not all(
        isinstance(a, dict) and isinstance(a.get("name"), str) for a in attributes
    ):
        raise ValueError("Incomplete profile")
    tenant = [a for a in attributes if a["name"] == "tenant_id"]
    if (
        len(tenant) != 1
        or tenant[0].get("multivalued") is not False
        or tenant[0].get("permissions") != {"view": ["admin"], "edit": ["admin"]}
        or profile.get("unmanagedAttributePolicy") not in (None, "ADMIN_VIEW", "ADMIN_EDIT")
    ):
        raise ValueError("Unexpected tenant profile")


def segment(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", value):
        raise ValueError("Invalid path segment")
    return value


def inspect_realm(get, expected_groups):
    check_profile(get("users/profile"))
    counts = get("groups/count?top=false")
    total = counts.get("count") if isinstance(counts, dict) else None
    if type(total) is not int or total < 0 or total != expected_groups:
        raise ValueError("Group inventory mismatch")

    seen = set()
    pending = [("groups", None)]
    while pending:
        path, expected_children = pending.pop()
        first = 0
        while True:
            page = get(f"{path}?first={first}&max=100")
            if not isinstance(page, list):
                raise ValueError("Invalid group page")
            if not page:
                break
            for entry in page:
                group_id = segment(entry.get("id") if isinstance(entry, dict) else None)
                if group_id in seen or len(seen) >= total:
                    raise ValueError("Repeated or unexpected group")
                seen.add(group_id)
                detail = get(f"groups/{group_id}")
                if not isinstance(detail, dict) or detail.get("id") != group_id:
                    raise ValueError("Missing group detail")
                attributes = detail.get("attributes")
                children = detail.get("subGroupCount")
                if not isinstance(attributes, dict) or type(children) is not int or children < 0:
                    raise ValueError("Incomplete group detail")
                if "tenant_id" in attributes:
                    raise GroupAssignment
                pending.append((f"groups/{group_id}/children", children))
            first += len(page)
        if expected_children is not None and first != expected_children:
            raise ValueError("Incomplete child list")
    if len(seen) != total:
        raise ValueError("Incomplete group list")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="Keycloak HTTPS base URL")
    parser.add_argument("realm")
    parser.add_argument(
        "--expected-groups", type=int, required=True, help="Independent count including subgroups"
    )
    args = parser.parse_args(argv)
    try:
        url = urlsplit(args.base_url)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
        ):
            raise ValueError("Invalid base URL")
        prefix = f"{url.path.rstrip('/')}/admin/realms/{segment(args.realm)}/"
        if sys.stdin.isatty():
            raise ValueError("Pipe a token on stdin")
        token = sys.stdin.read().strip()
        if not token or any(c.isspace() for c in token):
            raise ValueError("Invalid token")
        conn = HTTPSConnection(url.hostname, url.port, timeout=10)

        def get(path):
            conn.request("GET", prefix + path, headers={"Authorization": "Bearer " + token})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError("GET failed")
            return json.loads(response.read())

        try:
            inspect_realm(get, args.expected_groups)
        finally:
            conn.close()
    except GroupAssignment:
        print("STOP: group tenant_id present", file=sys.stderr)
        return 1
    except (ValueError, HTTPException, OSError, RecursionError, OverflowError):
        print("STOP: check profile, group visibility, inventory and connection", file=sys.stderr)
        return 1
    print("PASS: profile and group inventory checked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
