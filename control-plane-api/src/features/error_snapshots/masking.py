"""PII masking for error snapshots.

CAB-397: Ensures sensitive data is redacted before storage.
Tracks masked fields for audit purposes.
"""

import copy
import re
from typing import Any
from urllib.parse import unquote_plus

from pydantic import BaseModel, Field

# A name is secret when one of its words ends like this: clientSecret, X-Operator-Key,
# storage_secret_key, apikey, X-Hub-Signature-256. A list of exact names always misses one.
_SECRET_ENDINGS = (
    *("authorization", "cookie", "credential", "credentials", "key", "keys", "passphrase", "passwd"),
    *("password", "passwords", "secret", "secrets", "signature", "token", "tokens"),
)
# Unless its last word only describes the secret: token_url, api_key_prefix, credential_ref.
_DESCRIPTIVE_WORDS = frozenset(
    ["algorithm", "at", "count", "endpoint", "id", "length", "name", "prefix", "ref", "size", "type", "uri", "url"]
)
_WORD_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|[^A-Za-z0-9]+")
MAX_MASKED_PATHS = 200
_COUNTER = re.compile(r"^total_\w*s$|(?:^|_)cost_per_")
_NUMBER = re.compile(r"-?\d{1,15}(?:\.\d{1,15})?(?:[eE][+-]?\d{1,2})?")
_FORM = re.compile(r"[^\s=&]+=[^\s&]*(?:&[^\s=&]+=[^\s&]*)*")
# Names in other raw text: a multipart part, or JSON that does not parse.
_RAW_NAME = re.compile(r"""name\s*=\s*["']([^"']+)["']|(?<![\w.\[\]-])([\w.\[\]-]++)(?:=|\\?["']\s*:)""")


def _secret_words(name: str) -> list[str]:
    """Return the words of a field, parameter or header name that designate a secret."""
    words = [word.lower().rstrip("0123456789") for word in _WORD_BOUNDARY.split(name)]
    words = [word for word in words if word]
    if not words or words[-1] in _DESCRIPTIVE_WORDS or words[-2:] == ["idempotency", "key"]:
        return []
    if words[-2:] == ["header", "value"]:
        return words[-1:]
    return [word for word in words if word.endswith(_SECRET_ENDINGS)]


class MaskingConfig(BaseModel):
    """Configuration for PII masking."""

    # Headers to redact (case-insensitive)
    headers: list[str] = Field(
        default=[
            "authorization",
            "x-api-key",
            "x-auth-token",
            "cookie",
            "set-cookie",
            "x-csrf-token",
            "proxy-authorization",
            "x-amz-security-token",
            "x-forwarded-authorization",
            "dpop",
        ]
    )

    # JSON body paths to redact (dot notation, case-insensitive)
    body_paths: list[str] = Field(
        default=[
            "password",
            "passwd",
            "secret",
            "token",
            "access_token",
            "refresh_token",
            "id_token",
            "api_key",
            "apikey",
            "api-key",
            "private_key",
            "privatekey",
            "credit_card",
            "creditcard",
            "card_number",
            "cardnumber",
            "cvv",
            "cvc",
            "ssn",
            "social_security",
            "pin",
            "otp",
            "auth_code",
            "verification_code",
        ]
    )

    # Regex patterns for values (applied to all string values)
    patterns: list[str] = Field(
        default=[
            # Email addresses
            r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]++@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b",
            # Credit card numbers (with or without spaces/dashes)
            r"\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b",
            # SSN (US format)
            r"\b\d{3}-\d{2}-\d{4}\b",
            # JWT tokens (header.payload.signature)
            r"\beyJ[A-Za-z0-9_-]*\.eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]*\b",
            # AWS access key IDs
            r"\bAKIA[0-9A-Z]{16}\b",
            # Generic API keys (long alphanumeric strings)
            r"\b[a-zA-Z0-9]{32,}\b",
        ]
    )

    # Replacement value
    redacted_value: str = "[REDACTED]"

    # Maximum depth for recursive masking (prevent stack overflow)
    max_depth: int = 20


class PIIMasker:
    """Masks sensitive data in snapshots.

    Supports:
    - Header redaction by name
    - Body field redaction by path
    - Regex-based value redaction
    - Recursive nested structure handling
    - Tracking of masked fields for audit
    """

    def __init__(self, config: MaskingConfig | None = None):
        self.config = config or MaskingConfig()
        self._compiled_patterns = [
            re.compile(p, re.IGNORECASE) for p in self.config.patterns
        ]
        self._headers_lower = {h.lower() for h in self.config.headers}
        self._body_paths_lower = {p.lower() for p in self.config.body_paths}

    def is_secret_name(self, name: str) -> bool:
        return name.lower() in self._body_paths_lower or bool(_secret_words(name))

    def _is_secret_field(self, key: str, value: Any) -> bool:
        if key.lower() in self._body_paths_lower:
            return True
        words = _secret_words(key)
        if value is None or isinstance(value, bool):  # has_credentials
            return False
        # user_tokens_today and cost_per_token count, client_secret does not. Forms and URLs carry text.
        if isinstance(value, int | float) or (isinstance(value, str) and _NUMBER.fullmatch(value)):
            return not _COUNTER.search(key.lower()) and any(word not in ("tokens", "keys") for word in words)
        return bool(words)

    def _names_a_secret(self, text: str) -> bool:
        return any(self.is_secret_name(quoted or bare) for quoted, bare in _RAW_NAME.findall(text))

    def _mask_form(self, body: str, path: str) -> tuple[str, list[str]]:
        """Mask the values of a form in place: a replay needs the other fields untouched."""
        masked_paths: dict[str, None] = {}
        fields = []
        for field in body.split("&"):
            raw_name, _, raw_value = field.partition("=")
            name, value = unquote_plus(raw_name), unquote_plus(raw_value)
            if (
                self._is_secret_field(name, value)
                or any(pattern.search(value) for pattern in self._compiled_patterns)
                or self._names_a_secret(value)
            ):
                masked_paths[f"body.{path}.{name}" if path else f"body.{name}"] = None
                field = f"{raw_name}={self.config.redacted_value}"
            fields.append(field)
        return "&".join(fields), list(masked_paths)

    def mask_headers(
        self, headers: dict[str, str]
    ) -> tuple[dict[str, str], list[str]]:
        """Mask sensitive headers.

        Args:
            headers: HTTP headers dictionary

        Returns:
            Tuple of (masked_headers, list of masked header paths)
        """
        masked = {}
        masked_keys = []

        for key, value in headers.items():
            if key.lower() in self._headers_lower or self._is_secret_field(key, value):
                masked[key] = self.config.redacted_value
                masked_keys.append(f"headers.{key}")
            else:
                masked[key] = value

        return masked, masked_keys

    def mask_body(
        self, body: Any, path: str = "", depth: int = 0
    ) -> tuple[Any, list[str]]:
        """Recursively mask sensitive fields in body.

        Args:
            body: Request/response body (dict, list, or primitive)
            path: Current path in the structure (for tracking)
            depth: Current recursion depth

        Returns:
            Tuple of (masked_body, list of masked paths)
        """
        if body is None:
            return None, []

        # Prevent stack overflow on deeply nested structures
        if depth > self.config.max_depth or (depth == self.config.max_depth and isinstance(body, dict | list)):
            return self.config.redacted_value, [f"body.{path}"]

        masked_paths: list[str] = []

        if isinstance(body, dict):
            masked = {}
            # {"name": "client_secret", "value": "..."} describes a secret in two fields.
            labels = [value for key, value in body.items() if key.lower() in ("name", "key", "field", "label")]
            labelled = any(isinstance(label, str) and self.is_secret_name(label) for label in labels)
            for key, value in body.items():
                current_path = (f"{path}.{key}" if path else key)[:MAX_MASKED_PATHS]

                # Check if key matches sensitive paths
                if self._is_secret_field(key, value) or (labelled and key.lower() == "value"):
                    masked[key] = self.config.redacted_value
                    full_path = f"body.{current_path}" if path else f"body.{key}"
                    masked_paths.append(full_path)
                else:
                    # Recurse into nested structures
                    masked_value, nested_paths = self.mask_body(
                        value, current_path, depth + 1
                    )
                    masked[key] = masked_value
                    masked_paths.extend(nested_paths)

            return masked, masked_paths

        elif isinstance(body, list):
            masked_list: list[Any] = []
            for i, item in enumerate(body):
                current_path = f"{path}[{i}]"[:MAX_MASKED_PATHS]
                masked_item, nested_paths = self.mask_body(item, current_path, depth + 1)
                masked_list.append(masked_item)
                masked_paths.extend(nested_paths)

            return masked_list, masked_paths

        elif isinstance(body, str):
            # Check regex patterns for sensitive values
            if any(pattern.search(body) for pattern in self._compiled_patterns):
                return self.config.redacted_value, [f"body.{path}"] if path else []
            if _FORM.fullmatch(body):
                return self._mask_form(body, path)
            if self._names_a_secret(body):
                return self.config.redacted_value, [f"body.{path}" if path else "body"]
            return body, []

        else:
            # Numbers, bools, etc. - return as-is
            return body, []

    def mask_query_params(
        self, params: dict[str, str] | None
    ) -> tuple[dict[str, str] | None, list[str]]:
        """Mask sensitive query parameters.

        Args:
            params: Query parameters dictionary

        Returns:
            Tuple of (masked_params, list of masked param paths)
        """
        if not params:
            return None, []

        masked = {}
        masked_paths = []

        for key, value in params.items():
            if self._is_secret_field(key, value):
                masked[key] = self.config.redacted_value
                masked_paths.append(f"query.{key}")
            else:
                # Also check value against patterns
                masked_value = value
                if any(p.search(str(value)) for p in self._compiled_patterns) or self._names_a_secret(str(value)):
                    masked_value = self.config.redacted_value
                    masked_paths.append(f"query.{key}")
                masked[key] = masked_value

        return masked, masked_paths

    def mask_snapshot_data(
        self,
        headers: dict[str, str],
        body: Any,
        query_params: dict[str, str] | None = None,
    ) -> tuple[dict[str, str], Any, dict[str, str] | None, list[str]]:
        """Mask all sensitive data in a request/response.

        Args:
            headers: HTTP headers
            body: Request/response body
            query_params: URL query parameters

        Returns:
            Tuple of (masked_headers, masked_body, masked_query_params, all_masked_fields)
        """
        all_masked: list[str] = []

        # Mask headers
        masked_headers, header_paths = self.mask_headers(headers)
        all_masked.extend(header_paths)

        # Mask body (deep copy to avoid mutating original)
        masked_body, body_paths = self.mask_body(copy.deepcopy(body))
        all_masked.extend(body_paths)

        # Mask query params
        masked_params, param_paths = self.mask_query_params(query_params)
        all_masked.extend(param_paths)

        # The list serves the audit. A crafted body must not make it larger than the snapshot.
        all_masked = list(dict.fromkeys(path[:MAX_MASKED_PATHS] for path in all_masked))[:MAX_MASKED_PATHS]
        return masked_headers, masked_body, masked_params, all_masked


# Singleton instance with default config
default_masker = PIIMasker()


def mask_request(
    headers: dict[str, str],
    body: Any,
    query_params: dict[str, str] | None = None,
    config: MaskingConfig | None = None,
) -> tuple[dict[str, str], Any, dict[str, str] | None, list[str]]:
    """Convenience function for masking request data.

    Args:
        headers: HTTP headers
        body: Request body
        query_params: URL query parameters
        config: Optional custom masking config

    Returns:
        Tuple of (masked_headers, masked_body, masked_query_params, masked_fields)
    """
    masker = PIIMasker(config) if config else default_masker
    return masker.mask_snapshot_data(headers, body, query_params)
