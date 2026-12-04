"""External MCP tool integration."""

from vira_server.tools.mcp.adapter import MCPToolAdapter
from vira_server.tools.mcp.connection import MCPConnectionError, MCPServerConnection
from vira_server.tools.mcp.contracts import (
    MCPConnectResult,
    MCPPolicy,
    MCPPolicyRequest,
    MCPServerConfig,
    MCPServerCreateRequest,
    MCPToolInfo,
)
from vira_server.tools.mcp.manager import MCPManager

__all__ = [
    "MCPConnectResult",
    "MCPConnectionError",
    "MCPManager",
    "MCPPolicy",
    "MCPPolicyRequest",
    "MCPServerConfig",
    "MCPServerConnection",
    "MCPServerCreateRequest",
    "MCPToolAdapter",
    "MCPToolInfo",
]
