"""Translate a tool call into a canonical policy request."""
from __future__ import annotations

import json
import os
import posixpath
import shlex
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

from vira.security.command_policy import classify_command

from .types import AgentRef, PolicyRequest, Principal, Resource, ToolRef

_NAMESPACE_CAPABILITIES = {
    "web": ("network.fetch",),
    "database": ("database.read",),
    "vira": ("personal.read",),
}

# Framework-owned tools are not in the domain registry, but they still need a
# real policy identity. Without this table they fall through to unknown.tool and
# are denied before their handlers run.
_FRAMEWORK_TOOLS = {
    "delegate": (("agent.delegate",), "agent", "tool", "medium"),
    "subagent": (("agent.delegate",), "agent", "tool", "medium"),
    "question": (("agent.question",), "agent", "tool", "low"),
    "todo": (("agent.todo",), "agent", "tool", "low"),
    "skill": (("skill.load",), "agent", "tool", "low"),
    "tool_search": (("tool.search",), "internal", "tool", "low"),
}


def tool_facts(name: str, tool: Any,
               arguments: Optional[Dict[str, Any]] = None
               ) -> Tuple[Tuple[str, ...], str, str, str]:
    if tool is None and name in _FRAMEWORK_TOOLS:
        return _FRAMEWORK_TOOLS[name]
    capabilities = tuple(str(item) for item in
                         (getattr(tool, "capabilities", ()) or ()))
    environment = str(getattr(tool, "environment", "") or "")
    resource_kind = str(getattr(tool, "resource_kind", "") or "")
    risk = str(getattr(tool, "risk", "") or "")
    dynamic = getattr(tool, "policy_facts", None)
    if callable(dynamic):
        facts = dynamic(arguments or {}) or {}
        capabilities = tuple(str(item) for item in
                             (facts.get("capabilities") or capabilities))
        environment = str(facts.get("environment") or environment)
        resource_kind = str(facts.get("resource_kind") or resource_kind)
        risk = str(facts.get("risk") or risk)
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
            "mcp" if getattr(tool, "server_name", None) else
            "network" if name.startswith("web.") else "host")
    if not resource_kind:
        resource_kind = {
            "network": "url",
            "database": "sql",
            "mcp": "mcp",
            "knowledge": "knowledge",
            "personal": "personal",
            "device": "device",
        }.get(environment, "none")
    if not risk:
        risk = "medium" if environment == "host" else "low"
    return capabilities, environment, resource_kind, risk


def tool_ref(name: str, tool: Any,
             arguments: Optional[Dict[str, Any]] = None) -> ToolRef:
    capabilities, environment, resource_kind, risk = tool_facts(
        name, tool, arguments)
    actions = tuple(str(item) for item in
                    (getattr(getattr(tool, "permissions", None), "actions", []) or ()))
    return ToolRef(
        name=name, capabilities=capabilities, actions=actions,
        environment=environment, resource_kind=resource_kind, risk=risk,
        server=getattr(tool, "server_name", None),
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
    if ref.resource_kind == "knowledge":
        scopes = arguments.get("scopes")
        scope = arguments.get("scope")
        if not scope and isinstance(scopes, (list, tuple)) and scopes:
            scope = scopes[0]
        return Resource("knowledge", f"knowledge:{scope or '*'}")
    if ref.resource_kind == "device":
        return Resource("device", f"device:{arguments.get('device_id') or '*'}")
    if ref.resource_kind == "personal":
        return Resource("personal", "personal:context")
    if ref.resource_kind == "mcp":
        return Resource("mcp", f"mcp:{ref.server or 'unknown'}/{ref.name}")
    if ref.resource_kind == "event":
        return Resource("event", f"event:{arguments.get('event_type') or '*'}")
    return Resource("tool", f"tool:{ref.name}")


def capability_for_action(capabilities: Sequence[str], action: str) -> str:
    preferred = {
        "write": "filesystem.write",
        "read": "filesystem.read",
        "execute": "process.execute",
    }.get(str(action or "").lower())
    if preferred and preferred in capabilities:
        return preferred
    return str(capabilities[0]) if capabilities else "unknown.tool"


def _folder_pattern(resource: Resource) -> str:
    if resource.kind != "path":
        return resource.value
    value = str(resource.value or "")
    for prefix in ("workspace:/", "sandbox:/"):
        if not value.startswith(prefix):
            continue
        relative = value[len(prefix):]
        parent = posixpath.dirname(relative)
        return f"{prefix}{parent}/**" if parent else value
    return value


def approval_proposal(request: PolicyRequest) -> Dict[str, Any]:
    """Describe the resource scope a human can approve for this request."""
    exact = str(request.resource.value or "")
    return {
        "tool": request.tool.name,
        "capability": capability_for_action(
            request.tool.capabilities, request.action),
        "capabilities": list(request.tool.capabilities),
        "action": request.action,
        "resource_kind": request.resource.kind,
        "environment": request.tool.environment,
        "exact": exact,
        "folder": _folder_pattern(request.resource),
    }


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
    ref = tool_ref(name, tool, arguments)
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
