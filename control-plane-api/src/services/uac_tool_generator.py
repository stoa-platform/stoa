"""UAC → MCP Tool Generator (CAB-605).

Converts UAC contract endpoints into individual MCP tool definitions
stored in the mcp_generated_tools table for gateway discovery.
"""

import json
import re
import uuid

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.contract import Contract, McpGeneratedTool
from src.schemas.uac import UacContractSpec, UacEndpointSpec
from src.services.uac_validator import is_reserved_tool_name


class ToolNameError(ValueError):
    """A contract cannot publish its tools under the names it asks for."""


class UacToolGenerator:
    """Generates MCP tool definitions from UAC contract endpoints."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def generate_tools(
        self,
        contract: Contract,
        uac_spec: UacContractSpec,
    ) -> list[McpGeneratedTool]:
        """Generate MCP tools from a UAC spec (idempotent — replaces existing).

        Raises:
            ToolNameError: before any write, so the current tools stay in place.
        """
        if uac_spec.tenant_id != contract.tenant_id:
            raise ToolNameError("The specification does not belong to the tenant of this contract")
        names = [self._build_tool_name(uac_spec.tenant_id, uac_spec.name, ep) for ep in uac_spec.endpoints]
        await self._check_tool_names(contract, names)

        await self.db.execute(delete(McpGeneratedTool).where(McpGeneratedTool.contract_id == contract.id))

        tools: list[McpGeneratedTool] = []
        for endpoint, tool_name in zip(uac_spec.endpoints, names, strict=True):
            description = self._build_description(endpoint, uac_spec.display_name or uac_spec.name)
            input_schema = self._build_input_schema(endpoint)

            tool = McpGeneratedTool(
                id=uuid.uuid4(),
                contract_id=contract.id,
                tenant_id=contract.tenant_id,
                tool_name=tool_name,
                description=description,
                input_schema=json.dumps(input_schema) if input_schema else None,
                output_schema=(json.dumps(endpoint.output_schema) if endpoint.output_schema else None),
                backend_url=endpoint.backend_url,
                http_method=endpoint.methods[0] if endpoint.methods else "GET",
                path_pattern=endpoint.path,
                version=uac_spec.version,
                spec_hash=uac_spec.spec_hash,
                enabled=True,
            )
            self.db.add(tool)
            tools.append(tool)

        await self.db.flush()
        return tools

    async def _check_tool_names(self, contract: Contract, names: list[str]) -> None:
        """Refuse the names that the gateway would refuse: reserved, repeated or already owned."""
        seen: set[str] = set()
        for name in names:
            if is_reserved_tool_name(name):
                raise ToolNameError(f"Tool name '{name}' is reserved")
            if name in seen:
                raise ToolNameError(f"Tool name '{name}' is used by several endpoints")
            seen.add(name)

        # A disabled tool still holds its name inside its own tenant (unique index).
        result = await self.db.execute(
            select(McpGeneratedTool.tool_name).where(
                McpGeneratedTool.tool_name.in_(names),
                McpGeneratedTool.contract_id != contract.id,
                or_(McpGeneratedTool.tenant_id == contract.tenant_id, McpGeneratedTool.enabled.is_(True)),
            )
        )
        taken = sorted(result.scalars().all())
        if taken:
            # Never say which tenant or contract holds the name.
            raise ToolNameError(f"Tool name '{taken[0]}' is already in use")

    async def get_tools_for_contract(self, contract_id: uuid.UUID) -> list[McpGeneratedTool]:
        """List all generated tools for a contract."""
        result = await self.db.execute(select(McpGeneratedTool).where(McpGeneratedTool.contract_id == contract_id))
        return list(result.scalars().all())

    async def get_tools_for_tenant(self, tenant_id: str) -> list[McpGeneratedTool]:
        """List all enabled tools for a tenant (gateway discovery)."""
        result = await self.db.execute(
            select(McpGeneratedTool).where(
                McpGeneratedTool.tenant_id == tenant_id,
                McpGeneratedTool.enabled.is_(True),
            )
        )
        return list(result.scalars().all())

    async def invalidate_tools(self, contract_id: uuid.UUID) -> int:
        """Disable all tools for a contract. Returns count of disabled tools."""
        result = await self.db.execute(
            select(McpGeneratedTool).where(
                McpGeneratedTool.contract_id == contract_id,
                McpGeneratedTool.enabled.is_(True),
            )
        )
        tools = result.scalars().all()
        count = 0
        for tool in tools:
            tool.enabled = False
            count += 1
        await self.db.flush()
        return count

    @staticmethod
    def _build_tool_name(
        tenant_id: str,
        contract_name: str,
        endpoint: UacEndpointSpec,
    ) -> str:
        """Build MCP tool name: endpoint.llm.tool_name, else {tenant}:{contract}:{operation}."""
        if endpoint.llm and endpoint.llm.tool_name:
            return endpoint.llm.tool_name

        if endpoint.operation_id:
            op_id = re.sub(r"[^a-zA-Z0-9_]", "_", endpoint.operation_id).lower()
        else:
            path_slug = re.sub(r"[{}]", "", endpoint.path)
            path_slug = re.sub(r"[^a-zA-Z0-9/]", "_", path_slug).strip("/_")
            path_slug = path_slug.replace("/", "_")
            method = endpoint.methods[0].lower() if endpoint.methods else "get"
            op_id = f"{method}_{path_slug}"
        return f"{tenant_id}:{contract_name}:{op_id}"

    @staticmethod
    def _build_description(endpoint: UacEndpointSpec, contract_display: str) -> str:
        """Build human-readable description, enriched with endpoint.llm if present."""
        methods = ", ".join(endpoint.methods) if endpoint.methods else "GET"
        legacy = f"{methods} {endpoint.path} — {contract_display}"
        if endpoint.llm is None:
            return legacy
        lines = [
            legacy,
            f"Summary: {endpoint.llm.summary}",
            f"Intent: {endpoint.llm.intent}",
            f"Side effects: {endpoint.llm.side_effects}",
            f"Safe for agents: {endpoint.llm.safe_for_agents}",
            f"Requires human approval: {endpoint.llm.requires_human_approval}",
        ]
        if endpoint.llm.requires_human_approval:
            lines.append("HUMAN APPROVAL REQUIRED")
        return "\n".join(lines)

    @staticmethod
    def _build_input_schema(endpoint: UacEndpointSpec) -> dict | None:
        """Build input schema from explicit spec or path parameters."""
        if endpoint.input_schema:
            return endpoint.input_schema
        params = re.findall(r"\{(\w+)\}", endpoint.path)
        if not params:
            return None
        return {
            "type": "object",
            "properties": {p: {"type": "string", "description": f"Path parameter: {p}"} for p in params},
            "required": params,
        }
