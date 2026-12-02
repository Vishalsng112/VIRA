"""Translate a tool call into a canonical policy request."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

from vira.security.command_policy import classify_command

from .types import AgentRef, PolicyRequest, Principal, Resource, ToolRef

_NAMESPACE_CAPABILITIES = {
    "web": ("network.fetch",),
    "database": ("database.read",),
    "vira": ("personal.read",),
}


def tool_facts(name: str, tool: Any) -> Tuple[Tuple[str, ...], str, str, str]:
    capabilities = tuple(str(item) for item in
                         (getattr(tool, "capabilities", ()) or ()))
    environment = str(getattr(tool, "environment", "") or "")
    resource_kind = str(getattr(tool, "resource_kind", "") or "")
    risk = str(getattr(tool, "risk", "") or "")
    if not capabilities:
        namespace = name.split(".", 1)[0] if "." in name else ""
        if namespace in _NAMESPACE_CAPABILITIES:
            capabilities = _NAMESPACE_CAPABILITIES[namespace]
        elif namespace == "workspace":
            capabilities = ("filesystem.read",)
        elif namespace == "runtime":
            capabilities = ("process.inspect",)
        elif (namespace == "mcp_server"
              or getattr(tool, "server_name", None)
              or getattr(tool, "plugin_id", None)):
            capabilities = ("external.tool",)
        else:
            capabilities = ("unknown.tool",)
    if not environment:
        environment = "sandbox" if name == "workspace.sandbox" else (
            "network" if name.startswith("web.") else "host")
    if not resource_kind:
        resource_kind = {
            "network": "url",
            "database": "sql",
        }.get(environment, "none")
    if not risk:
        risk = "medium" if environment == "host" else "low"
    return capabilities, environment, resource_kind, risk


def tool_ref(name: str, tool: Any) -> ToolRef:
    capabilities, environment, resource_kind, risk = tool_facts(name, tool)
    actions = tuple(str(item) for item in
                    (getattr(getattr(tool, "permissions", None), "actions", []) or ()))
    return ToolRef(
        name=name, capabilities=capabilities, actions=actions,
        environment=environment, resource_kind=resource_kind, risk=risk,
    )


def _path_value(arguments: Dict[str, Any]) -> Optional[str]:
    for key in ("path", "file_path", "destination", "workspace_path"):
        value = arguments.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def resource_for(ref: ToolRef, arguments: Dict[str, Any],
                 workspace_root: Optional[str] = None) -> Resource:
    if ref.resource_kind == "path":
        value = _path_value(arguments) or "."
        root = Path(workspace_root or os.getcwd()).expanduser()
        candidate = Path(value).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        try:
            value = str(candidate.resolve().relative_to(root.resolve()))
        except (OSError, ValueError):
            return Resource("path", f"outside:{candidate}")
        prefix = "sandbox" if ref.environment == "sandbox" else "workspace"
        return Resource("path", f"{prefix}:/{value}")
    if ref.resource_kind == "command":
        command = arguments.get("command")
        executable = ""
        if isinstance(command, (list, tuple)) and command:
            executable = os.path.basename(str(command[0]))
        elif isinstance(command, str):
            executable = os.path.basename(command.strip().split(" ", 1)[0])
        return Resource("command", f"command:{executable or 'unknown'}")
    if ref.resource_kind == "url":
        return Resource("url", f"url:{arguments.get('url') or 'unknown'}")
    if ref.resource_kind == "sql":
        return Resource("sql", "db:query")
    return Resource("tool", f"tool:{ref.name}")


def command_class(ref: ToolRef, arguments: Dict[str, Any],
                  workspace_root: Optional[str] = None) -> Optional[str]:
    if ref.resource_kind != "command" or "command" not in arguments:
        return None
    return classify_command(
        arguments.get("command"),
        cwd=workspace_root or os.getcwd(),
        workspace_root=workspace_root or os.getcwd(),
    ).level


def build_request(*, name: str, tool: Any, action: str,
                  arguments: Dict[str, Any], user_id: Optional[int],
                  roles: Sequence[str] = (), organization_id: Optional[str] = None,
                  agent_id: Optional[str] = None, policy: str = "default",
                  workspace_root: Optional[str] = None,
                  run_id: Optional[str] = None) -> PolicyRequest:
    ref = tool_ref(name, tool)
    return PolicyRequest(
        principal=Principal(user_id=user_id, roles=tuple(roles),
                            organization_id=organization_id),
        agent=AgentRef(agent_id=agent_id, policy=policy),
        tool=ref,
        action=action,
        resource=resource_for(ref, arguments, workspace_root),
        command_class=command_class(ref, arguments, workspace_root),
        workspace_root=workspace_root,
        run_id=run_id,
        arguments=arguments,
    )
