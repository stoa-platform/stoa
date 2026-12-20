"""Slack message templates for deployment + promotion lifecycle events.

Deployment events (CAB-1413): deployment.started, deployment.completed,
deployment.failed, deployment.rolledback.

Promotion events (CAB-1706): promotion.pending_approval, promotion.approved,
promotion.completed, promotion.rolled_back.
"""

import html
from typing import Any
from urllib.parse import urlsplit

_MARKUP = str.maketrans("*_~", "\uff0a\uff3f\uff5e")


def _esc(value: object) -> str:
    return html.escape(str(value), quote=False).translate(_MARKUP)


def _esc_code(value: object) -> str:
    return html.escape(str(value), quote=False).replace("`", "'")


def _console_link(base: object) -> str:
    if not isinstance(base, str) or not base.isprintable() or any(c.isspace() or c in "|<>\\?#" for c in base):
        return ""
    try:
        url = urlsplit(base)
        if url.scheme != "https" or not url.hostname or url.username is not None or url.port == 0:
            return ""
    except ValueError:
        return ""
    return f"\n  → <{html.escape(base.rstrip('/'), quote=False)}/promotions|Review in Console>"


def _tenant_env(payload: dict[str, Any]) -> str:
    tenant = payload.get("tenant_id", "unknown")
    env = str(payload.get("environment", "unknown")).upper()
    return f"Tenant: {_esc(tenant)} | Env: {_esc(env)}"


def deploy_started(payload: dict[str, Any]) -> str:
    api = payload.get("api_name", payload.get("api_id", "unknown"))
    version = payload.get("version", "?")
    env = payload.get("environment", "unknown")
    user = payload.get("deployed_by", "system")
    return (
        f":rocket: Deploying *{_esc(api)}* v{_esc(version)} → *{_esc(env)}*\n"
        f"  {_tenant_env(payload)} | Started by: {_esc(user)}"
    )


def rollback_started(payload: dict[str, Any]) -> str:
    api = payload.get("api_name", payload.get("api_id", "unknown"))
    env = payload.get("environment", "unknown")
    user = payload.get("deployed_by", "system")
    rollback_of = payload.get("rollback_of", "")
    return (
        f":arrows_counterclockwise: Rolling back *{_esc(api)}* → *{_esc(env)}*\n"
        f"  {_tenant_env(payload)} | Initiated by: {_esc(user)}"
        + (f" | Reverting: `{_esc_code(str(rollback_of)[:8])}`" if rollback_of else "")
    )


def deploy_completed(payload: dict[str, Any]) -> str:
    api = payload.get("api_name") or payload.get("api_id") or "unknown"
    version = payload.get("version", "?")
    return f":white_check_mark: *{_esc(api)}* v{_esc(version)} deployed successfully\n  {_tenant_env(payload)}"


def deploy_failed(payload: dict[str, Any]) -> str:
    api = payload.get("api_name", payload.get("api_id", "unknown"))
    label = _esc_code(api or payload.get("api_id") or "unknown")
    version = _esc(payload.get("version", "?"))
    error = _esc(payload.get("error_message") or "unknown error")
    deployment_id = payload.get("deployment_id", "")
    hint = f"`stoa logs {label}`" if api and api != "unknown" else "`stoa deploy list`"
    return (
        f":x: *{label.translate(_MARKUP)}* v{version} FAILED — {error}\n"
        f"  {_tenant_env(payload)}\n"
        + (f"  Deployment: `{_esc_code(str(deployment_id)[:8])}`\n" if deployment_id else "")
        + f"  → Run: {hint}"
    )


def deploy_rolledback(payload: dict[str, Any]) -> str:
    api = payload.get("api_name", payload.get("api_id", "unknown"))
    rollback_version = payload.get("rollback_version") or payload.get("version", "?")
    return f":white_check_mark: *{_esc(api)}* rolled back to v{_esc(rollback_version)}\n  {_tenant_env(payload)}"


def _promotion_summary(payload: dict[str, Any]) -> str:
    api = payload.get("api_name", payload.get("api_id", "unknown"))
    source = str(payload.get("source_environment", "?")).upper()
    target = str(payload.get("target_environment", "?")).upper()
    return f"*{_esc(api)}* {_esc(source)} → {_esc(target)}"


def promotion_pending_approval(payload: dict[str, Any]) -> str:
    requester = payload.get("requested_by", "unknown")
    message = payload.get("message", "")
    tenant = payload.get("tenant_id", "unknown")
    is_prod = payload.get("target_environment", "") == "production"
    eyes = "4-eyes required — a different user must approve" if is_prod else "self-approval allowed"
    console_url = payload.get("console_url", "")
    note = f"\n  Message: _{_esc(message)}_" if message else ""
    link = _console_link(console_url)
    return (
        ":eyes: *Promotion awaiting approval*\n"
        f"  {_promotion_summary(payload)} | Tenant: {_esc(tenant)}\n"
        f"  Requested by: {_esc(requester)} | _{eyes}_{note}{link}"
    )


def promotion_approved(payload: dict[str, Any]) -> str:
    approved_by = payload.get("approved_by", "unknown")
    return (
        f":white_check_mark: *Promotion approved*\n"
        f"  {_promotion_summary(payload)} | Approved by: {_esc(approved_by)}"
    )


def promotion_rolled_back(payload: dict[str, Any]) -> str:
    requester = payload.get("requested_by", "unknown")
    return (
        f":arrows_counterclockwise: *Promotion rolled back*\n"
        f"  {_promotion_summary(payload)} | By: {_esc(requester)}"
    )


def format_message(event_type: str, payload: dict[str, Any]) -> str | None:
    """Return a formatted Slack message string for the given event type.

    Returns None if the event type is unrecognised (skip silently).
    """
    is_rollback = bool(payload.get("rollback_of"))

    match event_type:
        case "deployment.started":
            return rollback_started(payload) if is_rollback else deploy_started(payload)
        case "deployment.completed":
            return deploy_completed(payload)
        case "deployment.failed":
            return deploy_failed(payload)
        case "deployment.rolledback":
            return deploy_rolledback(payload)
        case "promotion.pending_approval":
            return promotion_pending_approval(payload)
        case "promotion.approved":
            return promotion_approved(payload)
        case "promotion.rolled_back":
            return promotion_rolled_back(payload)
        case _:
            return None
