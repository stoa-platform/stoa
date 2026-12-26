# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import asyncio

import pytest
from src.handlers import gateway_binding


@pytest.fixture(autouse=True)
def restarted_operator():
    """Each test starts with an operator that has not seen a binding yet."""
    gateway_binding._held.clear()
    gateway_binding._leaving.clear()
    gateway_binding._routes.clear()
    gateway_binding._removed.clear()
    gateway_binding._refused.clear()
    gateway_binding._changes = asyncio.Lock()
