"""Tool service: the single owner of tool catalog, invocation and audit."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from vira.kernel.component import ComponentContext
from vira.sdk import Capability, Manifest, ServiceComponent
from vira.tooling.catalog import ToolCatalog
from vira.tooling.contract import ToolContext
from vira.tooling.executor import ToolExecutor
from vira.tooling.registry import ToolRegistry


class ToolService(ServiceComponent):
    """Supervised authority for the tool registry and executor.

    Agents, API routes and workflows reach tools through this service instead
    of constructing a ``ToolRegistry`` or ``ToolExecutor`` themselves.
    """

    manifest = Manifest(
        id="service.tool",
        kind="service",
        version="1.0.0",
        provides=(
            Capability("tool.catalog", version=1, kind="port"),
            Capability("tool.invoke", version=1, kind="port"),
        ),
        permissions=("tool.read", "tool.write", "tool.execute"),
    )

    def __init__(self, *, approval_config: Optional[Dict[str, Any]] = None,
                 policy_config: Optional[Dict[str, Any]] = None) -> None:
        self.registry = ToolRegistry()
        self.executor = ToolExecutor(
            self.registry,
            approval_config=approval_config or {},
            policy_config=policy_config or {},
        )

    async def start(self, ctx: ComponentContext) -> None:
        await super().start(ctx)
        ctx.services.provide("tool.catalog", self, owner=ctx.component_id)
        ctx.services.provide("tool.invoke", self, owner=ctx.component_id)

    # ----------------------------------------------------------- catalog
    def list_tools(self) -> List[str]:
        return self.registry.list()

    def tools(self) -> List[Any]:
        return self.registry.tools()

    def metadata(self) -> List[Dict[str, Any]]:
        return self.registry.metadata()

    def get(self, name: str) -> Any:
        return self.registry.get(name)

    @property
    def catalog(self) -> ToolCatalog:
        return self.registry.catalog

    @property
    def version(self) -> int:
        return self.registry.version

    def tool_actions(self, name: str) -> List[str]:
        tool = self.registry.get(name)
        permissions = getattr(tool, "permissions", None)
        return list(getattr(permissions, "actions", []) or [])

    def tool_spec(self, name: str) -> Optional[Dict[str, Any]]:
        tool = self.registry.get(name)
        if tool is None:
            return None
        side_effects = getattr(tool, "side_effects", None)
        return {
            "name": name,
            "title": getattr(tool, "title", name),
            "description": getattr(tool, "description", "No description"),
            "when_to_use": getattr(tool, "when_to_use", ""),
            "when_not_to_use": getattr(tool, "when_not_to_use", ""),
            "parameters": (tool.get_schema()
                           if hasattr(tool, "get_schema") else {}),
            "provider": getattr(tool, "server_name", None) or "local",
            "category": "mcp" if "." in name else "local",
            "tags": [str(item) for item in (getattr(tool, "tags", ()) or ())],
            "aliases": [str(item) for item in
                        (getattr(tool, "aliases", ()) or ())],
            "side_effects": str(getattr(side_effects, "value",
                                        side_effects or "write")),
            "capabilities": [str(item) for item in
                             (getattr(tool, "capabilities", ()) or ())],
            "environment": str(getattr(tool, "environment", "host") or "host"),
            "resource_kind": str(getattr(tool, "resource_kind", "none") or "none"),
            "risk": str(getattr(tool, "risk", "low") or "low"),
            "actions": self.tool_actions(name),
            "idempotent": bool(getattr(tool, "idempotent", True)),
        }

    # ----------------------------------------------------------- providers
    def register_tool(self, tool: Any, qualified_name: Optional[str] = None, *,
                      owner: str = "", replace: bool = False) -> None:
        self.registry.register(tool, qualified_name=qualified_name,
                               owner=owner, replace=replace)

    def unregister_tool(self, name: str) -> bool:
        return self.registry.unregister(name)

    async def register_mcp_server(self, *args, **kwargs) -> List[str]:
        return await self.registry.register_mcp_server(*args, **kwargs)

    def remove_by_provider(self, provider: str) -> int:
        return self.registry.remove_by_provider(provider)

    async def close_all(self) -> None:
        await self.registry.close_all()

    # ---------------------------------------------------------- invocation
    async def execute(self, tool_name: str, *,
                      required_action: Optional[str] = None,
                      agent_id: Optional[str] = None,
                      correlation_id: Optional[str] = None,
                      caller_user_id: Optional[int] = None,
                      organization_id: Optional[str] = None,
                      approval_id: Optional[str] = None,
                      **kwargs) -> Any:
        return await self.executor.execute(
            tool_name,
            required_action=required_action,
            agent_id=agent_id,
            correlation_id=correlation_id,
            caller_user_id=caller_user_id,
            organization_id=organization_id,
            approval_id=approval_id,
            **kwargs,
        )

    async def invoke(self, tool_name: str, arguments: Optional[dict] = None,
                     context: Optional[ToolContext] = None,
                     **kwargs) -> Any:
        payload = dict(arguments or {})
        payload.update(kwargs)
        if context is not None:
            payload.setdefault("caller_user_id", context.user_id)
            payload.setdefault("agent_id", context.agent_id)
            payload.setdefault("organization_id", context.organization_id)
        return await self.execute(tool_name, **payload)

    def evaluate(self, *args, **kwargs):
        return self.executor.evaluate(*args, **kwargs)

    def decide_internal(self, *args, **kwargs):
        return self.executor.decide_internal(*args, **kwargs)

    # -------------------------------------------------- compatibility views
    @property
    def _approval_config(self) -> Dict[str, Any]:
        return self.executor._approval_config


def tool_service(*, approval_config: Optional[Dict[str, Any]] = None,
                 policy_config: Optional[Dict[str, Any]] = None) -> ToolService:
    return ToolService(approval_config=approval_config,
                       policy_config=policy_config)
