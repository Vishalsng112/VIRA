"""Small test doubles for the supervised agent control surface."""
from __future__ import annotations

from types import SimpleNamespace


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
