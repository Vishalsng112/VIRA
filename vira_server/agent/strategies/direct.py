"""Direct strategy with no tool calls."""

from __future__ import annotations

from vira_server.agent.contracts import TaskResult
from vira_server.agent.run_context import RunContext
from vira_server.agent.strategies.strategy import ToolLoopStrategy


class DirectStrategy(ToolLoopStrategy):
    name = "direct"
    use_tools = False

    async def run(self, context: RunContext) -> TaskResult:
        response = await context.call_model()
        return context.finish(response)
