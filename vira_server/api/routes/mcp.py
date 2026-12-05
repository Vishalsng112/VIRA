"""MCP server registry, catalog and policy HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import ForbiddenError
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.tools.mcp.contracts import (
    MCPConnectResult,
    MCPPolicy,
    MCPPolicyRequest,
    MCPServerConfig,
    MCPServerCreateRequest,
    MCPToolInfo,
)
from vira_server.tools.mcp.manager import MCPManager


def build_mcp_router(identity: IdentityService, manager: MCPManager) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    def admin(user: UserPrincipal) -> None:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")

    @router.get("/mcp/servers", response_model=list[MCPServerConfig])
    def list_servers(
        user: UserPrincipal = Depends(current_user),
    ) -> list[MCPServerConfig]:
        admin(user)
        return manager.list_servers()

    @router.post("/mcp/servers", response_model=MCPServerConfig)
    def create_server(
        body: MCPServerCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> MCPServerConfig:
        admin(user)
        return manager.create_server(body)

    @router.delete("/mcp/servers/{server_id}")
    async def delete_server(
        server_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        admin(user)
        return {"deleted": await manager.delete_server(server_id)}

    @router.post("/mcp/servers/{server_id}/connect", response_model=MCPConnectResult)
    async def connect_server(
        server_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> MCPConnectResult:
        admin(user)
        return await manager.connect(server_id)

    @router.post("/mcp/servers/{server_id}/refresh", response_model=MCPConnectResult)
    async def refresh_server(
        server_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> MCPConnectResult:
        admin(user)
        return await manager.refresh(server_id)

    @router.get("/mcp/servers/{server_id}/tools", response_model=list[MCPToolInfo])
    async def server_tools(
        server_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[MCPToolInfo]:
        return await manager.list_tools(server_id)

    @router.get("/mcp/tools", response_model=list[MCPToolInfo])
    def all_tools(
        user: UserPrincipal = Depends(current_user),
    ) -> list[MCPToolInfo]:
        return manager.all_tools()

    @router.post("/mcp/servers/{server_id}/policies", response_model=MCPPolicy)
    def add_policy(
        server_id: str,
        body: MCPPolicyRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> MCPPolicy:
        admin(user)
        return manager.add_policy(server_id, body)

    @router.get("/mcp/servers/{server_id}/policies", response_model=list[MCPPolicy])
    def list_policies(
        server_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[MCPPolicy]:
        return manager.list_policies(server_id)

    @router.delete("/mcp/servers/{server_id}/policies/{policy_id}")
    def delete_policy(
        server_id: str,
        policy_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        admin(user)
        return {"deleted": manager.delete_policy(server_id, policy_id)}

    return router
