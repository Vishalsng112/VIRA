"""Framework agent classes and built-in agents."""

from __future__ import annotations

from vira_server.agent.contracts import AgentDefinition, AgentMode


class BaseAgent:
    definition: AgentDefinition

    def __init__(self, service) -> None:
        self.service = service

    async def run(self, request):
        return await self.service.run(self.definition.name, request)

    async def stream(self, request):
        async for event in self.service.stream(self.definition.name, request):
            yield event


class ChatAgent(BaseAgent):
    definition = AgentDefinition(
        name="chat",
        description="Conversational VIRA assistant",
        prompt=(
            "You are VIRA Chat. Answer clearly, use available tools when useful "
            "and keep the conversation grounded in the user's context."
        ),
        mode=AgentMode.PRIMARY,
        policy="chat",
        max_steps=6,
        strategy="react",
    )


BUILTIN_AGENTS = (ChatAgent,)


def builtin_definitions() -> list[AgentDefinition]:
    return [agent.definition for agent in BUILTIN_AGENTS]
