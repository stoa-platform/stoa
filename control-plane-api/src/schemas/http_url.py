# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Check of the URLs that clients send and the API stores."""

from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator

from ..config import is_valid_http_url

# "" stands for no scheme. A browser runs or opens the last four itself.
_NOT_PRIVATE_SCHEMES = {"", "http", "https", "javascript", "data", "vbscript", "file"}


def required_http_url(url: str | None) -> str | None:
    """Refuse a URL that is not http(s), such as javascript:, or that is empty. None means that it was not sent."""
    if url is not None and not is_valid_http_url(url):
        raise ValueError("must be an http or https URL")
    return url


def optional_http_url(url: str | None) -> str | None:
    """Refuse a URL that is not http(s), such as javascript:. An empty value means no URL."""
    return required_http_url(url) if url else url


def redirect_uri(uri: str) -> str:
    """Refuse an address that does not lead back to an application after a login, such as javascript:.

    This is the exception to the http(s) rule. A native application has no web address: it gets the user
    back through a private scheme, such as com.example.app:/callback (RFC 8252) or myapp://callback. Any
    scheme is accepted, except those that a browser runs or opens itself.
    """
    if is_valid_http_url(uri) or urlsplit(uri).scheme not in _NOT_PRIVATE_SCHEMES:
        return uri
    raise ValueError("must be an http or https URL, or use the private scheme of a native application")


RedirectUri = Annotated[str, AfterValidator(redirect_uri)]
