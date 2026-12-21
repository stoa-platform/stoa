"""Regression tests for recursive metadata scrubbing (CAB-3262)."""

import copy
import json
import secrets

from control_plane.redaction import scrub_metadata

_KEY_PREFIX = "stoa" + "_sk_"


def _make_api_key() -> tuple[str, str]:
    """Build a synthetic API key and its hex suffix at runtime."""
    suffix = secrets.token_hex(8)
    return f"{_KEY_PREFIX}{suffix}", suffix


def _make_value(label: str) -> str:
    """Build a synthetic bearer, token, or welcome value at runtime."""
    return f"{label}-{secrets.token_hex(6)}"


# regression for CAB-3262
def test_regression_cab_3262_scrubs_nested_dict_list_and_tuple() -> None:
    bearer_val = _make_value("bearer")
    raw_bearer_val = _make_value("raw-bearer")
    list_bearer_val = _make_value("list-bearer")
    tuple_bearer_val = _make_value("tuple-bearer")
    api_key, api_key_hex = _make_api_key()
    nested_api_key, nested_api_key_hex = _make_api_key()
    list_api_key, list_api_key_hex = _make_api_key()
    nested_token_val = _make_value("nested-token")
    list_token_val = _make_value("list-token")
    welcome_val = _make_value("welcome")
    dict_welcome_val = _make_value("dict-welcome")

    payload = {
        "headers": {
            "Authorization": f"Bearer {bearer_val}",
            "x-custom-auth": f"Bearer {raw_bearer_val}",
            "x-request-id": "req-123",
        },
        "credentials": {
            "api_key": api_key,
            "nested": {
                "token": nested_token_val,
                "leaked_key": nested_api_key,
                "leaked_welcome": f"https://example.com/welcome/{dict_welcome_val}",
                "note": "nested-safe-note",
            },
        },
        "events": [
            f"/welcome/{welcome_val}",
            f"Authorization: Bearer {list_bearer_val}",
            f"key={list_api_key}",
            {"token": list_token_val, "label": "ok"},
            [1, 2.5, True, False, None],
        ],
        "tuple_data": (
            f"Bearer {tuple_bearer_val}",
            {"api_key": api_key, "safe": "tuple-safe"},
            (42, 3.14, True, None),
        ),
        "note": "safe top-level note",
        "count": 7,
        "ratio": 0.75,
        "enabled": True,
        "archived": False,
        "optional": None,
    }
    original = copy.deepcopy(payload)

    result = scrub_metadata(payload)

    # Input must not be mutated
    assert payload == original

    # No secret substring may remain anywhere in serialized output
    serialized = json.dumps(result)
    for sensitive in (
        bearer_val,
        raw_bearer_val,
        list_bearer_val,
        tuple_bearer_val,
        api_key,
        api_key_hex,
        nested_api_key,
        nested_api_key_hex,
        list_api_key,
        list_api_key_hex,
        nested_token_val,
        list_token_val,
        welcome_val,
        dict_welcome_val,
    ):
        assert sensitive not in serialized

    # Dict-level dropping and scrubbing
    assert result["headers"] == {
        "x-custom-auth": "Bearer [redacted]",
        "x-request-id": "req-123",
    }
    assert result["credentials"] == {
        "nested": {
            "note": "nested-safe-note",
        }
    }

    # List recursion: strings pass through scrub_text, nested dicts follow dict rules
    assert result["events"] == [
        "/welcome/[redacted]",
        "Authorization: Bearer [redacted]",
        f"key={_KEY_PREFIX}[redacted]",
        {"label": "ok"},
        [1, 2.5, True, False, None],
    ]

    # Tuple recursion preserves tuple type at every level
    assert isinstance(result["tuple_data"], tuple)
    assert isinstance(result["tuple_data"][2], tuple)
    assert result["tuple_data"] == (
        "Bearer [redacted]",
        {"safe": "tuple-safe"},
        (42, 3.14, True, None),
    )

    # Safe field and scalar types stay intact
    assert result["note"] == "safe top-level note"
    assert result["count"] == 7 and type(result["count"]) is int
    assert result["ratio"] == 0.75 and type(result["ratio"]) is float
    assert result["enabled"] is True
    assert result["archived"] is False
    assert result["optional"] is None


# regression for CAB-3262
def test_regression_cab_3262_falsy_input_returns_empty_dict() -> None:
    assert scrub_metadata(None) == {}
    assert scrub_metadata({}) == {}


# regression for CAB-3262
def test_regression_cab_3262_top_level_and_case_insensitive_keys() -> None:
    secret_val = _make_value("top-val")
    api_key, api_key_hex = _make_api_key()
    welcome_val = _make_value("top-invite")
    payload = {
        "API_KEY": api_key,
        "Access_Token": secret_val,
        "Password": secret_val,
        "custom_key_holder": api_key,
        "custom_welcome_holder": f"https://example.com/welcome/{welcome_val}",
        "custom_bearer_holder": f"Bearer {secret_val}",
        "note": "keep-me",
    }
    original = copy.deepcopy(payload)

    result = scrub_metadata(payload)

    assert payload == original
    assert result == {
        "custom_bearer_holder": "Bearer [redacted]",
        "note": "keep-me",
    }
    serialized = json.dumps(result)
    assert secret_val not in serialized
    assert api_key not in serialized
    assert api_key_hex not in serialized
    assert welcome_val not in serialized
