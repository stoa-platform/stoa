"""Regression tests for recursive metadata scrubbing (CAB-3262)."""

import copy
import json

from control_plane.redaction import scrub_metadata


# regression for CAB-3262
def test_regression_cab_3262_scrubs_nested_dict_list_and_tuple() -> None:
    fake_bearer_secret = "fake-test-value"
    fake_raw_bearer_secret = "fake-raw-bearer-token"
    fake_list_bearer_secret = "fake-list-bearer-token"
    fake_tuple_bearer_secret = "fake-tuple-bearer-token"
    fake_hex = "deadbeefdeadbeef"
    fake_key = f"stoa_sk_{fake_hex}"
    fake_nested_key = "stoa_sk_cafebabecafebabe"
    fake_list_key = "stoa_sk_0011223344556677"
    fake_nested_token = "fake-nested-token-value"
    fake_list_token = "fake-list-dict-token"
    fake_welcome_secret = "fake-invite-welcome-token"
    fake_dict_welcome_secret = "fake-dict-welcome-token"

    payload = {
        "headers": {
            "Authorization": f"Bearer {fake_bearer_secret}",
            "x-custom-auth": f"Bearer {fake_raw_bearer_secret}",
            "x-request-id": "req-123",
        },
        "credentials": {
            "api_key": fake_key,
            "nested": {
                "token": fake_nested_token,
                "leaked_key": fake_nested_key,
                "leaked_welcome": f"https://example.com/welcome/{fake_dict_welcome_secret}",
                "note": "nested-safe-note",
            },
        },
        "events": [
            f"/welcome/{fake_welcome_secret}",
            f"Authorization: Bearer {fake_list_bearer_secret}",
            f"key={fake_list_key}",
            {"token": fake_list_token, "label": "ok"},
            [1, 2.5, True, False, None],
        ],
        "tuple_data": (
            f"Bearer {fake_tuple_bearer_secret}",
            {"api_key": fake_key, "safe": "tuple-safe"},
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
    for secret in (
        fake_bearer_secret,
        fake_raw_bearer_secret,
        fake_list_bearer_secret,
        fake_tuple_bearer_secret,
        fake_hex,
        "cafebabecafebabe",
        "0011223344556677",
        fake_nested_token,
        fake_list_token,
        fake_welcome_secret,
        fake_dict_welcome_secret,
    ):
        assert secret not in serialized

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
        "key=stoa_sk_[redacted]",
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
    fake_secret = "fake-test-value"
    fake_key = "stoa_sk_deadbeefdeadbeef"
    payload = {
        "API_KEY": fake_key,
        "Access_Token": fake_secret,
        "Password": fake_secret,
        "custom_key_holder": fake_key,
        "custom_welcome_holder": "https://example.com/welcome/fake-top-invite",
        "custom_bearer_holder": f"Bearer {fake_secret}",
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
    assert fake_secret not in serialized
    assert "deadbeefdeadbeef" not in serialized
    assert "fake-top-invite" not in serialized
