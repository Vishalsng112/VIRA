"""CLI for explaining policy decisions."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from vira.doctor import load_config
from vira.security.policy import build_request, explain, load_policy


def _tool(name: str):
    from vira.tooling.servers import all_tools
    from vira.tooling.servers.workspace.sandbox import SandboxTool

    for tool in [*all_tools(), SandboxTool]:
        if tool.qualified_name() == name:
            return tool
    return None


def explain_request(*, config_path: Optional[str] = None,
                    agent: str = "chatbot", policy: Optional[str] = None,
                    tool: str = "runtime.run", action: str = "execute",
                    path: Optional[str] = None, command: Optional[str] = None,
                    url: Optional[str] = None, sql: Optional[str] = None,
                    role: str = "user") -> str:
    config = load_config(config_path)
    policy_config = (config.get("security") or {}).get("policy") or {}
    engine = load_policy(policy_config)
    arguments: Dict[str, Any] = {}
    if path:
        arguments["path"] = path
    if command:
        arguments["command"] = command
    if url:
        arguments["url"] = url
    if sql:
        arguments["sql"] = sql
    request = build_request(
        name=tool,
        tool=_tool(tool),
        action=action,
        arguments=arguments,
        user_id=None,
        roles=(role,),
        agent_id=agent,
        policy=policy or engine.default_policy,
        workspace_root=os.getcwd(),
    )
    return explain(engine.decide(request), request)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="vira policy explain")
    parser.add_argument("--config", default=None)
    parser.add_argument("--agent", default="chatbot")
    parser.add_argument("--policy", default=None)
    parser.add_argument("--tool", default="runtime.run")
    parser.add_argument("--action", default="execute")
    parser.add_argument("--path", default=None)
    parser.add_argument("--command", default=None)
    parser.add_argument("--url", default=None)
    parser.add_argument("--sql", default=None)
    parser.add_argument("--role", default="user")
    args = parser.parse_args(argv)
    print(explain_request(
        config_path=args.config, agent=args.agent, policy=args.policy,
        tool=args.tool, action=args.action, path=args.path,
        command=args.command, url=args.url, sql=args.sql, role=args.role,
    ))
    return 0
