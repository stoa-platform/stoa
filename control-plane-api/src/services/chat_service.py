"""Chat service — business logic for conversations and message streaming (CAB-286/287).

Orchestrates conversation CRUD, message persistence, provider streaming,
agentic tool-calling loop, Kafka metering events, and usage statistics.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, distinct, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..config import settings
from ..models.chat import ChatConversation, ChatMessage
from ..repositories.chat_token_usage_repository import ChatTokenUsageRepository
from ..services.audit_service import AuditService
from ..services.chat_provider import AnthropicProvider, ChatProviderProtocol, GatewayAnthropicProvider
from ..services.chat_security import (
    CONVERSATION_TIMEOUT_HOURS,
    JAILBREAK_REFUSAL,
    build_system_prompt,
    detect_jailbreak,
    sanitize_tool_output,
)
from ..services.chat_tools import CHAT_TOOLS, MUTATION_TOOLS, TOOL_RBAC, execute_tool, filter_tools_for_role
from ..services.encryption_service import decrypt_auth_config, encrypt_auth_config

logger = logging.getLogger(__name__)

# Provider registry — extend when adding new LLM backends


def _build_providers() -> dict[str, ChatProviderProtocol]:
    from ..config import settings

    if settings.CHAT_GATEWAY_URL and settings.CHAT_GATEWAY_API_KEY:
        return {
            "anthropic": GatewayAnthropicProvider(
                gateway_url=settings.CHAT_GATEWAY_URL,
                gateway_api_key=settings.CHAT_GATEWAY_API_KEY,
            ),
        }
    return {"anthropic": AnthropicProvider()}


_PROVIDERS: dict[str, ChatProviderProtocol] = _build_providers()


class ChatService:
    """Stateless service; receives a DB session per call."""

    MAX_TOOL_ITERATIONS = 3

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Conversation CRUD
    # ------------------------------------------------------------------

    async def create_conversation(
        self,
        *,
        tenant_id: str,
        user_id: str,
        title: str = "New conversation",
        provider: str = "anthropic",
        model: str = "claude-sonnet-4-20250514",
        system_prompt: str | None = None,
        session_fingerprint: str | None = None,
    ) -> ChatConversation:
        conv = ChatConversation(
            tenant_id=tenant_id,
            user_id=user_id,
            title=title,
            provider=provider,
            model=model,
            system_prompt=system_prompt,
            status="active",
            session_fingerprint=session_fingerprint,
            last_active_at=datetime.now(UTC),
        )
        self.session.add(conv)
        await self.session.flush()
        return conv

    async def list_conversations(
        self,
        tenant_id: str,
        user_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
    ) -> tuple[list[ChatConversation], int]:
        base = select(ChatConversation).where(
            ChatConversation.tenant_id == tenant_id,
            ChatConversation.user_id == user_id,
        )
        if status:
            base = base.where(ChatConversation.status == status)

        count_q = select(func.count()).select_from(base.subquery())
        total = (await self.session.execute(count_q)).scalar_one()

        rows_q = base.order_by(ChatConversation.updated_at.desc()).offset(offset).limit(limit)
        rows = (await self.session.execute(rows_q)).scalars().all()
        return list(rows), total

    async def get_conversation(
        self,
        conversation_id: UUID,
        tenant_id: str,
        user_id: str,
    ) -> ChatConversation | None:
        q = (
            select(ChatConversation)
            .options(selectinload(ChatConversation.messages))
            .where(
                ChatConversation.id == conversation_id,
                ChatConversation.tenant_id == tenant_id,
                ChatConversation.user_id == user_id,
            )
        )
        return (await self.session.execute(q)).scalar_one_or_none()

    async def update_conversation(
        self,
        conversation_id: UUID,
        tenant_id: str,
        user_id: str,
        *,
        title: str,
    ) -> ChatConversation | None:
        q = select(ChatConversation).where(
            ChatConversation.id == conversation_id,
            ChatConversation.tenant_id == tenant_id,
            ChatConversation.user_id == user_id,
        )
        conv = (await self.session.execute(q)).scalar_one_or_none()
        if conv is None:
            return None
        conv.title = title
        await self.session.flush()
        return conv

    async def delete_conversation(
        self,
        conversation_id: UUID,
        tenant_id: str,
        user_id: str,
    ) -> bool:
        conv = await self.get_conversation(conversation_id, tenant_id, user_id)
        if conv is None:
            return False
        await self.session.delete(conv)
        await self.session.flush()
        return True

    # ------------------------------------------------------------------
    # Archive / restore (CAB-289)
    # ------------------------------------------------------------------

    async def archive_conversation(
        self,
        conversation_id: UUID,
        tenant_id: str,
        user_id: str,
        *,
        status: str,
    ) -> ChatConversation | None:
        q = select(ChatConversation).where(
            ChatConversation.id == conversation_id,
            ChatConversation.tenant_id == tenant_id,
            ChatConversation.user_id == user_id,
        )
        conv = (await self.session.execute(q)).scalar_one_or_none()
        if conv is None:
            return None
        conv.status = status
        await self.session.flush()
        return conv

    # ------------------------------------------------------------------
    # Tenant cascade delete (CAB-289)
    # ------------------------------------------------------------------

    async def delete_tenant_conversations(self, tenant_id: str) -> int:
        """Delete ALL conversations for a tenant (cascade). Returns count deleted."""
        count_q = select(func.count()).select_from(
            select(ChatConversation.id).where(ChatConversation.tenant_id == tenant_id).subquery()
        )
        total = (await self.session.execute(count_q)).scalar_one()

        if total > 0:
            await self.session.execute(delete(ChatConversation).where(ChatConversation.tenant_id == tenant_id))
            await self.session.flush()
        return total

    # ------------------------------------------------------------------
    # GDPR retention purge (CAB-289)
    # ------------------------------------------------------------------

    async def purge_expired_conversations(self, tenant_id: str, *, retention_days: int = 90) -> int:
        """Delete archived conversations older than retention_days. Returns count purged."""
        cutoff = datetime.now(UTC) - timedelta(days=retention_days)
        count_q = select(func.count()).select_from(
            select(ChatConversation.id)
            .where(
                ChatConversation.tenant_id == tenant_id,
                ChatConversation.status == "archived",
                ChatConversation.updated_at < cutoff,
            )
            .subquery()
        )
        total = (await self.session.execute(count_q)).scalar_one()

        if total > 0:
            await self.session.execute(
                delete(ChatConversation).where(
                    ChatConversation.tenant_id == tenant_id,
                    ChatConversation.status == "archived",
                    ChatConversation.updated_at < cutoff,
                )
            )
            await self.session.flush()
        return total

    # ------------------------------------------------------------------
    # Usage statistics
    # ------------------------------------------------------------------

    async def get_user_usage(self, tenant_id: str, user_id: str) -> dict[str, int]:
        """Return token usage stats for a single user."""
        conv_count_q = select(func.count()).select_from(
            select(ChatConversation.id)
            .where(
                ChatConversation.tenant_id == tenant_id,
                ChatConversation.user_id == user_id,
            )
            .subquery()
        )
        total_conversations = (await self.session.execute(conv_count_q)).scalar_one()

        msg_q = (
            select(
                func.count(ChatMessage.id),
                func.coalesce(func.sum(func.cast(ChatMessage.token_count, func.text())), 0),
            )
            .join(ChatConversation, ChatMessage.conversation_id == ChatConversation.id)
            .where(
                ChatConversation.tenant_id == tenant_id,
                ChatConversation.user_id == user_id,
            )
        )
        row = (await self.session.execute(msg_q)).one()
        return {
            "total_conversations": total_conversations,
            "total_messages": row[0],
            "total_tokens": int(row[1]) if row[1] else 0,
        }

    async def get_tenant_usage(self, tenant_id: str) -> dict[str, Any]:
        """Return token usage stats for an entire tenant (admin)."""
        conv_count_q = select(func.count()).select_from(
            select(ChatConversation.id).where(ChatConversation.tenant_id == tenant_id).subquery()
        )
        total_conversations = (await self.session.execute(conv_count_q)).scalar_one()

        msg_q = (
            select(
                func.count(ChatMessage.id),
                func.coalesce(func.sum(func.cast(ChatMessage.token_count, func.text())), 0),
            )
            .join(ChatConversation, ChatMessage.conversation_id == ChatConversation.id)
            .where(ChatConversation.tenant_id == tenant_id)
        )
        row = (await self.session.execute(msg_q)).one()

        users_q = select(func.count(distinct(ChatConversation.user_id))).where(ChatConversation.tenant_id == tenant_id)
        unique_users = (await self.session.execute(users_q)).scalar_one()

        return {
            "tenant_id": tenant_id,
            "total_conversations": total_conversations,
            "total_messages": row[0],
            "total_tokens": int(row[1]) if row[1] else 0,
            "unique_users": unique_users,
        }

    async def get_model_distribution(self, tenant_id: str) -> list[dict[str, Any]]:
        """Return conversation count grouped by model for a tenant."""
        q = (
            select(
                ChatConversation.model,
                func.count(ChatConversation.id).label("conversations"),
            )
            .where(ChatConversation.tenant_id == tenant_id)
            .group_by(ChatConversation.model)
            .order_by(func.count(ChatConversation.id).desc())
        )
        rows = (await self.session.execute(q)).all()
        return [{"model": r.model, "conversations": r.conversations} for r in rows]

    # ------------------------------------------------------------------
    # Message streaming
    # ------------------------------------------------------------------

    async def send_message(
        self,
        *,
        conversation_id: UUID,
        tenant_id: str,
        user_id: str,
        content: str,
        api_key: str,
        user_roles: list[str] | None = None,
        session_fingerprint: str | None = None,
        client_ip: str | None = None,
        source: str = "console",
    ) -> AsyncIterator[dict[str, Any]]:
        """Persist user message, call provider with agentic tool loop, persist + stream."""

        conv = await self.get_conversation(conversation_id, tenant_id, user_id)
        if conv is None:
            yield {"event": "error", "data": {"error": "Conversation not found"}}
            return

        # Session timeout enforcement (CAB-1653)
        if conv.last_active_at and datetime.now(UTC) - conv.last_active_at > timedelta(
            hours=CONVERSATION_TIMEOUT_HOURS
        ):
            yield {
                "event": "error",
                "data": {"error": "Conversation expired due to inactivity"},
            }
            return

        # Session fingerprint mismatch warning (CAB-1653) — non-blocking in Phase 1
        if session_fingerprint and conv.session_fingerprint and session_fingerprint != conv.session_fingerprint:
            logger.warning(
                "Session fingerprint mismatch: conversation=%s, expected=%s, got=%s",
                conversation_id,
                conv.session_fingerprint[:8],
                session_fingerprint[:8],
            )

        # Budget enforcement (CAB-288) — check before streaming
        budget = settings.CHAT_TOKEN_BUDGET_DAILY
        if budget > 0:
            repo = ChatTokenUsageRepository(self.session)
            daily_usage = await repo.get_daily_user_usage(tenant_id, user_id)
            if daily_usage >= budget:
                yield {
                    "event": "error",
                    "data": {
                        "error": "Daily token budget exceeded",
                        "tokens_used": daily_usage,
                        "budget": budget,
                    },
                }
                return

        # Jailbreak detection (CAB-1656) — check before persisting
        jailbreak = detect_jailbreak(content)
        if jailbreak:
            logger.warning("Jailbreak attempt detected: pattern=%s, conversation=%s", jailbreak, conversation_id)
            await self._audit(
                tenant_id=tenant_id,
                user_id=user_id,
                action="chat_message",
                resource_type="chat_message",
                resource_id=str(conversation_id),
                outcome="denied",
                client_ip=client_ip,
                details={"jailbreak_pattern": jailbreak},
            )
            yield {"event": "message", "data": {"content": JAILBREAK_REFUSAL}}
            yield {"event": "message_end", "data": {"stop_reason": "end_turn", "input_tokens": 0, "output_tokens": 0}}
            return

        # Persist the user message
        user_msg = ChatMessage(
            conversation_id=conv.id,
            role="user",
            content=content,
            source=source,
        )
        self.session.add(user_msg)
        await self.session.flush()

        # Auto-title: replace default title with first user message (CAB-289)
        if conv.title == "New conversation":
            auto_title = content[:80].strip()
            if auto_title:
                conv.title = auto_title

        # Build message history for the provider
        history = self._build_history(conv, content)

        provider = _PROVIDERS.get(conv.provider)
        if provider is None:
            yield {
                "event": "error",
                "data": {"error": f"Unknown provider: {conv.provider}"},
            }
            return

        # Agentic loop: call LLM, execute tools if requested, repeat
        total_input_tokens = 0
        total_output_tokens = 0
        all_tool_calls: list[dict[str, Any]] = []

        for _iteration in range(self.MAX_TOOL_ITERATIONS + 1):
            full_text: list[str] = []
            current_tool: dict[str, Any] | None = None
            tool_input_json = ""
            tool_calls: list[dict[str, Any]] = []
            stop_reason = "end_turn"

            async for event in provider.stream_response(
                api_key=api_key,
                model=conv.model,
                messages=history,
                system_prompt=build_system_prompt(conv.system_prompt),
                tools=filter_tools_for_role(CHAT_TOOLS, user_roles) if user_roles else CHAT_TOOLS,
            ):
                evt_type = event.get("event", "")

                if evt_type == "content_delta":
                    full_text.append(event["data"].get("delta", ""))
                    yield event

                elif evt_type == "tool_use_start":
                    current_tool = {
                        "tool_use_id": event["data"]["tool_use_id"],
                        "tool_name": event["data"]["tool_name"],
                    }
                    tool_input_json = ""
                    yield event

                elif evt_type == "tool_input_delta":
                    tool_input_json += event["data"].get("delta", "")

                elif evt_type == "content_block_stop":
                    if current_tool is not None:
                        try:
                            parsed_input = json.loads(tool_input_json) if tool_input_json else {}
                        except json.JSONDecodeError:
                            parsed_input = {}
                        tool_calls.append({**current_tool, "input": parsed_input})
                        current_tool = None
                        tool_input_json = ""

                elif evt_type == "message_end":
                    total_input_tokens += event["data"].get("input_tokens", 0)
                    total_output_tokens += event["data"].get("output_tokens", 0)
                    stop_reason = event["data"].get("stop_reason", "end_turn")
                    if stop_reason != "tool_use":
                        yield event

                else:
                    yield event

            # If the LLM wants to use tools, execute them and re-call
            if stop_reason == "tool_use" and tool_calls:
                all_tool_calls.extend(tool_calls)

                # Build structured assistant message with tool_use blocks
                assistant_content: list[dict[str, Any]] = []
                if "".join(full_text):
                    assistant_content.append({"type": "text", "text": "".join(full_text)})
                for tc in tool_calls:
                    assistant_content.append(
                        {
                            "type": "tool_use",
                            "id": tc["tool_use_id"],
                            "name": tc["tool_name"],
                            "input": tc["input"],
                        }
                    )
                history.append({"role": "assistant", "content": assistant_content})

                # Execute each tool and build tool_result messages
                tool_results: list[dict[str, Any]] = []
                has_pending_confirmation = False
                for tc in tool_calls:
                    # Mutation tools require user confirmation (CAB-1816 Phase 2)
                    if tc["tool_name"] in MUTATION_TOOLS:
                        yield {
                            "event": "confirmation_required",
                            "data": {
                                "tool_use_id": tc["tool_use_id"],
                                "tool_name": tc["tool_name"],
                                "tool_input": tc["input"],
                                "description": f"This will {tc['tool_name'].replace('_', ' ')} — please confirm.",
                            },
                        }
                        tool_results.append(
                            {
                                "type": "tool_result",
                                "tool_use_id": tc["tool_use_id"],
                                "content": json.dumps(
                                    {
                                        "status": "pending_confirmation",
                                        "message": "Action requires user confirmation. Waiting for approval.",
                                    }
                                ),
                            }
                        )
                        has_pending_confirmation = True
                        continue

                    raw_result = await execute_tool(
                        tc["tool_name"],
                        tc["input"],
                        self.session,
                        user_roles=user_roles,
                        user_id=user_id,
                        tenant_id=tenant_id,
                    )
                    result = sanitize_tool_output(raw_result, user_roles=user_roles)
                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": tc["tool_use_id"],
                            "content": result,
                        }
                    )
                    # Audit tool call (CAB-1654)
                    has_error = '"error"' in raw_result if isinstance(raw_result, str) else False
                    await self._audit(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        action="chat_tool_call",
                        resource_type="chat_tool",
                        resource_name=tc["tool_name"],
                        resource_id=str(conversation_id),
                        outcome="failure" if has_error else "success",
                        client_ip=client_ip,
                        details={"tool_name": tc["tool_name"], "input_keys": list(tc["input"].keys())},
                    )
                    yield {
                        "event": "tool_use_result",
                        "data": {
                            "tool_use_id": tc["tool_use_id"],
                            "tool_name": tc["tool_name"],
                            "result": result,
                        },
                    }

                # If any mutation tool is pending confirmation, stop the loop
                if has_pending_confirmation:
                    break
                history.append({"role": "user", "content": tool_results})
                continue  # Re-call the LLM with tool results

            # No more tool calls — done
            break

        # Persist assistant message with tool data
        total_tokens = total_input_tokens + total_output_tokens
        tool_data = json.dumps(all_tool_calls) if all_tool_calls else None
        assistant_msg = ChatMessage(
            conversation_id=conv.id,
            role="assistant",
            content="".join(full_text),
            token_count=str(total_tokens) if total_tokens else None,
            tool_use=tool_data,
            source=source,
        )
        self.session.add(assistant_msg)

        # Touch conversation updated_at + last_active_at (CAB-1653)
        await self.session.execute(
            update(ChatConversation)
            .where(ChatConversation.id == conv.id)
            .values(updated_at=func.now(), last_active_at=func.now())
        )
        await self.session.flush()

        # Emit Kafka metering event (best-effort, non-blocking)
        if total_tokens:
            await self._emit_metering_event(
                tenant_id=tenant_id,
                user_id=user_id,
                conversation_id=str(conv.id),
                model=conv.model,
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
                source=source,
            )

    # ------------------------------------------------------------------
    # Tool confirmation execution (CAB-1816 Phase 2)
    # ------------------------------------------------------------------

    async def execute_confirmed_tool(
        self,
        *,
        conversation_id: UUID,
        tenant_id: str,
        user_id: str,
        tool_name: str,
        tool_input: dict[str, Any],
        approved: bool,
        user_roles: list[str] | None = None,
        client_ip: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Execute a previously deferred mutation tool after user confirmation."""
        if not approved:
            yield {
                "event": "tool_use_result",
                "data": {
                    "tool_use_id": "confirmed",
                    "tool_name": tool_name,
                    "result": json.dumps({"status": "cancelled", "message": "User cancelled the action."}),
                },
            }
            yield {"event": "message_end", "data": {"stop_reason": "end_turn", "input_tokens": 0, "output_tokens": 0}}
            return

        if tool_name not in MUTATION_TOOLS:
            yield {
                "event": "error",
                "data": {"error": f"Tool '{tool_name}' is not a mutation tool"},
            }
            return

        allowed_roles = TOOL_RBAC.get(tool_name, [])
        if user_roles is not None and not any(r in allowed_roles for r in user_roles):
            yield {"event": "error", "data": {"error": "Access denied"}}
            return

        raw_result = await execute_tool(
            tool_name, tool_input, self.session, user_roles=user_roles, user_id=user_id, tenant_id=tenant_id
        )
        result = sanitize_tool_output(raw_result, user_roles=user_roles)

        await self._audit(
            tenant_id=tenant_id,
            user_id=user_id,
            action="chat_tool_call",
            resource_type="chat_tool",
            resource_name=tool_name,
            resource_id=str(conversation_id),
            outcome="failure" if '"error"' in raw_result else "success",
            client_ip=client_ip,
            details={"tool_name": tool_name, "confirmed": True},
        )

        yield {
            "event": "tool_use_result",
            "data": {
                "tool_use_id": "confirmed",
                "tool_name": tool_name,
                "result": result,
            },
        }
        yield {"event": "message_end", "data": {"stop_reason": "end_turn", "input_tokens": 0, "output_tokens": 0}}

    # ------------------------------------------------------------------
    # Tenant API key helpers
    # ------------------------------------------------------------------

    @staticmethod
    def encrypt_api_key(api_key: str) -> str:
        """Encrypt a provider API key for DB storage."""
        return encrypt_auth_config({"api_key": api_key})

    @staticmethod
    def decrypt_api_key(encrypted: str) -> str:
        """Decrypt a provider API key from DB storage."""
        data = decrypt_auth_config(encrypted)
        return data.get("api_key", "")

    async def get_tenant_api_key(self, tenant_id: str) -> str | None:
        """Read the encrypted chat provider API key from tenant settings."""
        from ..models.tenant import Tenant

        q = select(Tenant).where(Tenant.id == tenant_id)
        tenant = (await self.session.execute(q)).scalar_one_or_none()
        if tenant is None:
            return None
        encrypted = (tenant.settings or {}).get("chat_provider_api_key")
        if not encrypted:
            return None
        return self.decrypt_api_key(encrypted)

    async def set_tenant_api_key(self, tenant_id: str, api_key: str) -> bool:
        """Encrypt and store the chat provider API key in tenant settings."""
        from ..models.tenant import Tenant

        q = select(Tenant).where(Tenant.id == tenant_id)
        tenant = (await self.session.execute(q)).scalar_one_or_none()
        if tenant is None:
            return False
        settings = dict(tenant.settings or {})
        settings["chat_provider_api_key"] = self.encrypt_api_key(api_key)
        tenant.settings = settings
        await self.session.flush()
        return True

    # ------------------------------------------------------------------
    # Audit helpers (CAB-1654)
    # ------------------------------------------------------------------

    async def _audit(
        self,
        *,
        tenant_id: str,
        user_id: str,
        action: str,
        resource_type: str,
        resource_id: str | None = None,
        resource_name: str | None = None,
        outcome: str = "success",
        client_ip: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Record a chat audit event. Never raises — logs errors instead."""
        try:
            svc = AuditService(self.session)
            await svc.record_event(
                tenant_id=tenant_id,
                action=action,
                method="CHAT",
                path="/chat",
                resource_type=resource_type,
                resource_id=resource_id,
                resource_name=resource_name,
                actor_id=user_id,
                outcome=outcome,
                client_ip=client_ip,
                details=details,
            )
        except Exception:
            logger.warning("Failed to record chat audit event", exc_info=True)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_history(conv: ChatConversation, latest_content: str) -> list[dict[str, Any]]:
        """Build the message list for the provider from persisted messages.

        Reconstructs structured content blocks for messages with tool_use data.
        """
        msgs: list[dict[str, Any]] = []
        if conv.messages:
            for m in sorted(conv.messages, key=lambda x: x.created_at):
                if m.role not in ("user", "assistant"):
                    continue
                # Reconstruct tool_use blocks from persisted JSON
                if m.role == "assistant" and m.tool_use:
                    try:
                        tool_data = json.loads(m.tool_use)
                    except (json.JSONDecodeError, TypeError):
                        tool_data = None
                    if tool_data:
                        content_blocks: list[dict[str, Any]] = []
                        if m.content:
                            content_blocks.append({"type": "text", "text": m.content})
                        for tc in tool_data:
                            content_blocks.append(
                                {
                                    "type": "tool_use",
                                    "id": tc["tool_use_id"],
                                    "name": tc["tool_name"],
                                    "input": tc.get("input", {}),
                                }
                            )
                        msgs.append({"role": "assistant", "content": content_blocks})
                        # Add corresponding tool_result user message
                        tool_results = [
                            {
                                "type": "tool_result",
                                "tool_use_id": tc["tool_use_id"],
                                "content": tc.get("result", ""),
                            }
                            for tc in tool_data
                        ]
                        msgs.append({"role": "user", "content": tool_results})
                        continue
                msgs.append({"role": m.role, "content": m.content})
        if not msgs or msgs[-1].get("content") != latest_content:
            msgs.append({"role": "user", "content": latest_content})
        return msgs

    @staticmethod
    async def _emit_metering_event(
        *,
        tenant_id: str,
        user_id: str,
        conversation_id: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        source: str = "console",
    ) -> None:
        """Emit a chat.tokens_used Kafka event (best-effort)."""
        try:
            from ..services import kafka_service

            await kafka_service.publish(
                topic="stoa.chat.tokens_used",
                event_type="chat.tokens_used",
                tenant_id=tenant_id,
                user_id=user_id,
                payload={
                    "conversation_id": conversation_id,
                    "model": model,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": input_tokens + output_tokens,
                    "source": source,
                },
            )
        except Exception:
            logger.warning("Failed to emit chat metering event", exc_info=True)
