"""Small test doubles for the supervised agent control surface."""
from __future__ import annotations

from types import SimpleNamespace


def tool_actions(tool) -> list:
    permissions = getattr(tool, "permissions", None)
    return list(getattr(permissions, "actions", []) or [])


def tool_spec(name: str, tool) -> dict:
    side_effects = getattr(tool, "side_effects", "write")
    side_effects = getattr(side_effects, "value", side_effects)
    get_schema = getattr(tool, "get_schema", None)
    return {
        "name": name,
        "title": getattr(tool, "title", name),
        "description": getattr(tool, "description", "No description"),
        "when_to_use": getattr(tool, "when_to_use", ""),
        "when_not_to_use": getattr(tool, "when_not_to_use", ""),
        "parameters": get_schema() if callable(get_schema) else {},
        "provider": getattr(tool, "server_name", None) or "local",
        "category": "mcp" if "." in name else "local",
        "tags": [str(item) for item in (getattr(tool, "tags", ()) or ())],
        "aliases": [str(item) for item in (getattr(tool, "aliases", ()) or ())],
        "side_effects": str(side_effects or "write"),
        "capabilities": [str(item) for item in
                         (getattr(tool, "capabilities", ()) or ())],
        "environment": str(getattr(tool, "environment", "host") or "host"),
        "resource_kind": str(getattr(tool, "resource_kind", "none") or "none"),
        "risk": str(getattr(tool, "risk", "low") or "low"),
        "actions": tool_actions(tool),
        "idempotent": bool(getattr(tool, "idempotent", True)),
    }


class FakeAgentRegistry:
    def __init__(self):
        self._agents = {}

    async def register(self, agent):
        self._agents[agent.agent_id] = agent
        return agent.agent_id

    async def unregister(self, agent_id):
        return self._agents.pop(agent_id, None) is not None

    async def get_instance(self, agent_id):
        return self._agents.get(agent_id)

    async def list_agents(self, state=None):
        return [
            SimpleNamespace(agent_id=agent.agent_id, name=agent.name,
                            state=agent.state)
            for agent in self._agents.values()
        ]
