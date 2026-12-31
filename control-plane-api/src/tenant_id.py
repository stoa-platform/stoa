# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Tenant identifier rules shared by authentication and provisioning."""

import re

MAX_TENANT_ID_LENGTH = 128
# New tenants use a narrower limit than stored IDs and signed claims.
MAX_NEW_TENANT_ID_LENGTH = 64
_TENANT_ID_PATTERN = re.compile(rf"[A-Za-z0-9][A-Za-z0-9_.:-]{{0,{MAX_TENANT_ID_LENGTH - 1}}}")
# Owner of a record whose tenant is unknown. No tenant can hold this name.
UNATTRIBUTED_TENANT_ID = "__unattributed__"
_RESERVED_TENANT_IDS = frozenset({"default", "platform", "__platform__", UNATTRIBUTED_TENANT_ID})


def is_valid_tenant_id(value: str) -> bool:
    return _TENANT_ID_PATTERN.fullmatch(value) is not None and value not in _RESERVED_TENANT_IDS


def is_valid_new_tenant_id(value: str) -> bool:
    return len(value) <= MAX_NEW_TENANT_ID_LENGTH and is_valid_tenant_id(value)
