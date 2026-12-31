"""Mappers: translate Control Plane specs to stoa-gateway admin API format."""

from __future__ import annotations


def _declared_paths(openapi_spec: object) -> list[str] | None:
    """Path templates that an API declares, relative to its backend URL.

    None when it declares none: the gateway then accepts any path. The spec that
    the platform writes for an API created without one does not count.
    """
    items = openapi_spec.get("paths") if isinstance(openapi_spec, dict) else None
    if not isinstance(items, dict):
        return None
    return [path for path, item in items.items() if str(path).startswith("/") and not _is_generated(item)] or None


def _is_generated(path_item: object) -> bool:
    operations = path_item.values() if isinstance(path_item, dict) else ()
    return any(isinstance(operation, dict) and operation.get("x-stoa-generated") for operation in operations)


def map_api_spec_to_stoa(api_spec: dict, tenant_id: str) -> dict:
    """Map CP desired_state / api_spec to stoa-gateway admin API payload.

    The stoa-gateway admin API expects:
    {id, name, tenant_id, path_prefix, backend_url, methods, spec_hash,
     openapi_spec (optional), declared_paths (optional), activated, require_auth}
    """
    api_name = api_spec.get("api_name", api_spec.get("apiName", "unknown"))
    api_id = api_spec.get("api_id", api_name)
    envoy_prefix = api_spec.get("path_prefix") if api_spec.get("target_gateway_type") == "envoy" else None
    result: dict = {
        "id": api_spec.get("api_catalog_id", ""),
        "api_id": api_id,
        "name": api_name,
        "tenant_id": tenant_id,
        "path_prefix": envoy_prefix or f"/apis/{api_id}",
        "backend_url": api_spec.get("backend_url", api_spec.get("url", "")),
        "methods": api_spec.get("methods", ["GET", "POST", "PUT", "DELETE"]),
        "spec_hash": api_spec.get("spec_hash", ""),
        "activated": api_spec.get("activated", True),
        "require_auth": True,
    }
    # Pass through raw OpenAPI spec for outbound-only delivery to on-premise gateways (CAB-1929)
    if api_spec.get("openapi_spec") is not None:
        result["openapi_spec"] = api_spec["openapi_spec"]
    if declared_paths := _declared_paths(api_spec.get("openapi_spec")):
        result["declared_paths"] = declared_paths
    return result


def map_policy_to_stoa(policy_spec: dict) -> dict:
    """Map CP policy spec to stoa-gateway admin API payload.

    The stoa-gateway admin API expects:
    {id, name, policy_type, config, priority, api_id}
    """
    return {
        "id": policy_spec.get("id", ""),
        "name": policy_spec.get("name", ""),
        "policy_type": policy_spec.get("type", ""),
        "config": policy_spec.get("config", {}),
        "priority": policy_spec.get("priority", 100),
        "api_id": policy_spec.get("api_id", ""),
    }


def map_app_spec_to_route(app_spec: dict) -> dict:
    """Convert enriched app_spec to stoa-gateway sync_api format (CAB-1121 Phase 3).

    Used by provision_application to register the API route on the gateway
    before pushing the rate-limit policy.
    """
    api_id = app_spec.get("api_id", "")
    tenant_id = app_spec.get("tenant_id", "")
    app_name = app_spec.get("application_name", "unknown")
    return {
        "api_catalog_id": api_id,
        "api_name": app_name,
        "backend_url": app_spec.get("backend_url", ""),
        "methods": app_spec.get("methods", ["GET", "POST", "PUT", "DELETE"]),
        "spec_hash": "",
        "activated": True,
        "tenant_id": tenant_id,
    }


def map_quota_to_policy(app_spec: dict, subscription_id: str) -> dict | None:
    """Convert plan quota fields from enriched app_spec to rate-limit policy (CAB-1121 Phase 3).

    Returns None if no rate-limit quotas are defined.
    """
    rate_per_minute = app_spec.get("rate_limit_per_minute")
    rate_per_second = app_spec.get("rate_limit_per_second")

    if not rate_per_minute and not rate_per_second:
        return None

    consumer_ext_id = app_spec.get("consumer_external_id", "unknown")
    plan_slug = app_spec.get("plan_slug", "default")

    config = {
        "maxRequests": rate_per_minute or (rate_per_second * 60 if rate_per_second else 100),
        "intervalSeconds": 60,
    }

    # Include daily/monthly limits when present (CAB-1121 Phase 4)
    daily_limit = app_spec.get("daily_request_limit")
    monthly_limit = app_spec.get("monthly_request_limit")
    if daily_limit:
        config["dailyLimit"] = daily_limit
    if monthly_limit:
        config["monthlyLimit"] = monthly_limit

    return {
        "id": f"quota-{subscription_id}",
        "name": f"rate-limit-{consumer_ext_id}-{plan_slug}",
        "type": "rate_limit",
        "api_id": app_spec.get("api_id", ""),
        "config": config,
        "priority": 50,
    }


def _non_empty_str(value: object) -> str | None:
    """Return a stripped string, or None when the value is not a non-empty string."""
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _requires_tool_auth(llm: dict | None) -> bool:
    if llm is None:
        return False
    require_details = llm.get("require_authorization_details")
    return (
        llm.get("required_acr") is not None
        or llm.get("max_auth_age_secs") is not None
        or (require_details is not None and require_details is not False)
    )


def map_uac_to_stoa_contract(contract_spec: dict) -> dict:
    """Map a UacContractSpec dict to the stoa-gateway /admin/contracts payload.

    The gateway expects:
    {name, version, tenant_id, display_name, description, classification,
     endpoints: [{path, methods, backend_url, operation_id, input_schema, output_schema}],
     required_policies, policies?, status, source_spec_url, spec_hash,
     inbound_auth?, inbound_auth_audience?, public?}

    When set, ``policies`` must be a list of ``{type, config}`` objects.

    Caller authentication fields are optional and only sent when set:
    - ``inbound_auth`` / ``inbound_auth_audience`` (also read from the
      ``inboundAuth`` / ``inboundAuthAudience`` aliases) when non-empty strings;
    - ``public`` only when it is the boolean ``True``. Gateways that do not know
      the field ignore it, and an absent field means ``false``.
    """
    payload = {
        "name": contract_spec.get("name", ""),
        "version": contract_spec.get("version", "1.0.0"),
        "tenant_id": contract_spec.get("tenant_id", ""),
        "display_name": contract_spec.get("display_name"),
        "description": contract_spec.get("description"),
        "classification": contract_spec.get("classification", "H"),
        "endpoints": [
            {
                "path": ep.get("path", ""),
                "methods": ep.get("methods", []),
                "backend_url": ep.get("backend_url", ""),
                "operation_id": ep.get("operation_id"),
                "input_schema": ep.get("input_schema"),
                "output_schema": ep.get("output_schema"),
                **({"llm": ep["llm"]} if _requires_tool_auth(ep.get("llm")) else {}),
            }
            for ep in contract_spec.get("endpoints", [])
        ],
        "required_policies": contract_spec.get("required_policies", []),
        "status": contract_spec.get("status", "draft"),
        "source_spec_url": contract_spec.get("source_spec_url"),
        "spec_hash": contract_spec.get("spec_hash"),
    }

    policies = contract_spec.get("policies")
    if policies is not None:
        if not isinstance(policies, list):
            raise ValueError("policies must be a list of {type, config} objects")
        for policy in policies:
            if (
                not isinstance(policy, dict)
                or policy.keys() != {"type", "config"}
                or not isinstance(policy["type"], str)
                or not isinstance(policy["config"], dict)
            ):
                raise ValueError("each policy must contain a string type and an object config")
        payload["policies"] = policies

    inbound_auth = _non_empty_str(contract_spec.get("inbound_auth", contract_spec.get("inboundAuth")))
    if inbound_auth is not None:
        payload["inbound_auth"] = inbound_auth
    inbound_auth_audience = _non_empty_str(
        contract_spec.get("inbound_auth_audience", contract_spec.get("inboundAuthAudience"))
    )
    if inbound_auth_audience is not None:
        payload["inbound_auth_audience"] = inbound_auth_audience
    if contract_spec.get("public") is True:
        payload["public"] = True
    return payload
