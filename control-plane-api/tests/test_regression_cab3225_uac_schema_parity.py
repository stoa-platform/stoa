# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""CAB-3225: the Control Plane ships an exact copy of the stoa-uac schema."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

API = Path(__file__).resolve().parents[1]
GATEWAY = API.parent / "stoa-gateway"
CANONICAL = GATEWAY / "crates/stoa-uac/uac-contract-v1.schema.json"
MIRROR = API / "src/schemas/uac_contract_v1_schema.json"

CONTRACT = {"name": "demo-api", "version": "1.0.0", "tenant_id": "demo", "classification": "H", "status": "published"}
ENDPOINT = {"path": "/orders", "methods": ["GET"], "backend_url": "https://example.test/orders"}
PROVIDER = {"name": "demo", "model": "small", "backend_url": "https://example.test/llm", "priority": 1}
CAPABILITY = {"capability": "chat", "providers": [PROVIDER]}
CONFIG = {"capabilities": [CAPABILITY]}


@pytest.fixture(scope="module")
def validator() -> Draft202012Validator:
    schema = json.loads(CANONICAL.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def test_regression_cab3225_schema_parity() -> None:
    assert MIRROR.is_file() and not MIRROR.is_symlink()
    canonical = CANONICAL.read_bytes()
    mirror = MIRROR.read_bytes()
    assert mirror == canonical
    assert mirror.decode("utf-8") == canonical.decode("utf-8")
    assert json.loads(mirror) == json.loads(canonical)


def test_regression_cab3225_compatibility_symlink() -> None:
    legacy = GATEWAY / CANONICAL.name
    assert legacy.is_symlink()
    assert legacy.resolve(strict=True) == CANONICAL.resolve(strict=True)


def test_regression_cab3225_canonical_schema(validator: Draft202012Validator) -> None:
    schema = validator.schema
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["$id"] == "https://gostoa.dev/schemas/uac-contract-v1.json"
    assert schema["title"] == "UAC Contract v1.0"
    assert schema["required"] == ["name", "version", "tenant_id", "classification", "status"]
    assert schema["additionalProperties"] is False
    props = schema["properties"]
    assert props["classification"]["$ref"] == "#/$defs/Classification"
    assert props["status"]["$ref"] == "#/$defs/ContractStatus"
    assert props["endpoints"]["items"]["$ref"] == "#/$defs/UacEndpoint"
    assert props["endpoints"]["default"] == []
    assert "minItems" not in props["endpoints"]
    assert props["llm_config"]["oneOf"] == [{"$ref": "#/$defs/LlmConfig"}, {"type": "null"}]
    assert props["llm_config"]["default"] is None

    defs = schema["$defs"]
    objects = {"UacEndpoint", "EndpointLlm", "EndpointLlmExample", "LlmConfig", "LlmCapability", "LlmProvider"}
    assert set(defs) == objects | {"Classification", "ContractStatus"}
    for name in objects:
        assert defs[name]["type"] == "object", name
        assert defs[name]["additionalProperties"] is False, name
    capabilities = defs["LlmCapability"]["properties"]["capability"]["enum"]
    assert capabilities == ["chat", "summarize", "embed", "classify", "generate"]


@pytest.mark.parametrize(
    ("fields", "valid"),
    [
        ({"status": "draft"}, True),
        ({"status": "draft", "endpoints": [], "llm_config": None}, True),
        ({"status": "deprecated"}, True),
        ({}, False),
        ({"endpoints": []}, False),
        ({"llm_config": None}, False),
        ({"endpoints": [], "llm_config": None}, False),
        ({"endpoints": [ENDPOINT]}, True),
        ({"llm_config": CONFIG}, True),
        ({"endpoints": [], "llm_config": CONFIG}, True),
        ({"endpoints": [ENDPOINT], "llm_config": CONFIG}, True),
        ({"endpoints": [], "llm_config": {}}, False),
        ({"endpoints": [ENDPOINT], "llm_config": {}}, False),
        ({"endpoints": [ENDPOINT], "unknown": True}, False),
    ],
)
def test_regression_cab3225_publication_rules(validator: Draft202012Validator, fields: dict, valid: bool) -> None:
    assert validator.is_valid(CONTRACT | fields) is valid


@pytest.mark.parametrize(
    ("config", "valid"),
    [
        (CONFIG | {"default_timeout_ms": None}, True),
        (CONFIG | {"default_timeout_ms": 1000}, True),
        (CONFIG | {"default_timeout_ms": 300000}, True),
        (CONFIG | {"default_timeout_ms": 999}, False),
        (CONFIG | {"default_timeout_ms": 300001}, False),
        ({"capabilities": []}, False),
        ({"capabilities": [CAPABILITY | {"capability": "extract"}]}, False),
        ({"capabilities": [CAPABILITY | {"providers": []}]}, False),
        ({"capabilities": [CAPABILITY | {"providers": [PROVIDER | {"priority": 0}]}]}, False),
        ({"capabilities": [CAPABILITY | {"providers": [PROVIDER | {"priority": 1.5}]}]}, False),
    ],
)
def test_regression_cab3225_llm_constraints(validator: Draft202012Validator, config: dict, valid: bool) -> None:
    assert validator.is_valid(CONTRACT | {"llm_config": config}) is valid


@pytest.mark.parametrize(
    ("fields", "valid"),
    [
        ({"path": ""}, False),
        ({"methods": []}, False),
        ({"backend_url": ""}, False),
        ({"input_schema": {}, "output_schema": None}, True),
        ({"input_schema": None, "output_schema": {}}, True),
        ({"input_schema": []}, False),
        ({"output_schema": "invalid"}, False),
        ({"unknown": True}, False),
    ],
)
def test_regression_cab3225_endpoint_constraints(validator: Draft202012Validator, fields: dict, valid: bool) -> None:
    assert validator.is_valid(CONTRACT | {"endpoints": [ENDPOINT | fields]}) is valid


@pytest.mark.parametrize(
    "filename",
    [
        "01-rest-api.json",
        "02-graphql-api.json",
        "03-grpc-service.json",
        "04-websocket-api.json",
        "05-mcp-tool.json",
        "06-llm-contract.json",
    ],
)
def test_regression_cab3225_examples(validator: Draft202012Validator, filename: str) -> None:
    example = API / "examples/uac" / filename
    validator.validate(json.loads(example.read_text(encoding="utf-8")))
