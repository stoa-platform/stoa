"""Regression coverage for the chat system prompt's tenant isolation claims."""

from src.services.chat_security import build_system_prompt


def test_regression_cab_2718_system_prompt_describes_current_tenant_isolation() -> None:
    prompt = build_system_prompt(None)

    assert "one Keycloak application realm with a group per tenant" in prompt
    assert "a shared PostgreSQL database" in prompt
    assert (
        "The gateway and control-plane API enforce tenant access through "
        "fail-closed application-level checks based on the verified tenant_id claim" in prompt
    )
    assert "PostgreSQL row-level security (RLS) remains Proposed under ADR-077 and is pending implementation" in prompt
    assert "schema-per-tenant" not in prompt
