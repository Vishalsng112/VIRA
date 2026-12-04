"""Contracts for external MCP servers, tools and policies."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from vira_server.core.contracts import StrictModel


class MCPServerConfig(StrictModel):
    server_id: str
    name: str
    transport: str = "stdio"
    command: str = ""
    args: tuple[str, ...] = ()
    env: dict[str, str] = Field(default_factory=dict)
    url: str = ""
    status: str = "configured"
    allowed_tools: tuple[str, ...] = ()
    denied_tools: tuple[str, ...] = ()
    last_error: str = ""


class MCPServerCreateRequest(StrictModel):
    name: str
    transport: str = "stdio"
    command: str = ""
    args: tuple[str, ...] = ()
    env: dict[str, str] = Field(default_factory=dict)
    url: str = ""
    allowed_tools: tuple[str, ...] = ()
    denied_tools: tuple[str, ...] = ()


class MCPToolInfo(StrictModel):
    server_id: str
    server_name: str
    name: str
    qualified_name: str
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)


class MCPConnectResult(StrictModel):
    server_id: str
    status: str
    tools: int = 0
    instructions: str = ""
    error: str = ""


class MCPPolicy(StrictModel):
    policy_id: str
    server_id: str
    subject_type: str = "default"
    subject_id: str = ""
    allowed: bool = True
    allowed_tools: tuple[str, ...] = ()
    denied_tools: tuple[str, ...] = ()


class MCPPolicyRequest(StrictModel):
    subject_type: str = "default"
    subject_id: str = ""
    allowed: bool = True
    allowed_tools: tuple[str, ...] = ()
    denied_tools: tuple[str, ...] = ()
