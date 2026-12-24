# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Body of the errors raised with HTTPException, for the OpenAPI contract."""

from typing import Any

from pydantic import BaseModel


class ErrorDetail(BaseModel):
    """Error answer of FastAPI."""

    detail: str


def unavailable(description: str) -> dict[int | str, dict[str, Any]]:
    """Document the 503 answer of a route whose data source can be down."""
    return {503: {"model": ErrorDetail, "description": description}}
