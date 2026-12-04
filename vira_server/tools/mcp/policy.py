"""MCP server policy and permission evaluation."""

from __future__ import annotations

from vira_server.tools.contracts import ToolContext
from vira_server.tools.mcp.contracts import MCPPolicy, MCPServerConfig


def is_allowed(
    server: MCPServerConfig,
    policies: list[MCPPolicy],
    tool_name: str,
    context: ToolContext,
) -> bool:
    if server.allowed_tools and tool_name not in server.allowed_tools:
        return False
    if tool_name in server.denied_tools:
        return False
    applicable = [
        policy for policy in policies
        if _matches(policy, context)
    ]
    if not applicable:
        return True
    rank = {"user": 0, "org": 1, "role": 2, "default": 3}
    applicable.sort(key=lambda item: rank.get(item.subject_type, 9))
    policy = applicable[0]
    if not policy.allowed:
        return False
    if tool_name in policy.denied_tools:
        return False
    if policy.allowed_tools and tool_name not in policy.allowed_tools:
        return False
    return True


def _matches(policy: MCPPolicy, context: ToolContext) -> bool:
    principal = context.principal
    user_id = context.user_id
    roles: tuple[str, ...] = ()
    if principal is not None:
        user_id = getattr(principal, "user_id", user_id)
        roles = tuple(getattr(principal, "roles", ()) or ())
    if policy.subject_type == "default":
        return policy.subject_id in ("", "*", "all")
    if policy.subject_type == "user":
        return user_id is not None and policy.subject_id == str(user_id)
    if policy.subject_type == "role":
        return policy.subject_id in roles
    if policy.subject_type == "org":
        return (
            context.organization_id is not None
            and policy.subject_id == str(context.organization_id)
        )
    return False
