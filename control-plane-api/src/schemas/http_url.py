# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Check of the optional URLs that clients send and the API stores."""

from ..config import is_valid_http_url


def optional_http_url(url: str | None) -> str | None:
    """Refuse a URL that is not http(s), such as javascript:. An empty value means no URL."""
    if url and not is_valid_http_url(url):
        raise ValueError("must be an http or https URL")
    return url
