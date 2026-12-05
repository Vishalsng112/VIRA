"""Strategy contract and the shared tool-calling loop."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod

from vira_server.agent.contracts import TaskResult
from vira_server.agent.run_context import RunContext
from vira_server.integrations.contracts import LLMResponse
from vira_server.tools.contracts import ToolCall


class Strategy(ABC):
    name: str
    use_tools: bool = True

    @abstractmethod
    async def run(self, context: RunContext) -> TaskResult:
        raise NotImplementedError


class ToolLoopStrategy(Strategy):
    use_tools = True

    async def answer(self, context: RunContext) -> LLMResponse | TaskResult:
        last_signature: tuple | None = None
        repeats = 0
        for index in range(max(1, context.definition.max_steps)):
            if context.should_cancel():
                return context.cancelled()
            response = await context.call_model()
            if not response.tool_calls or not context.use_tools:
                return response
            signature = tuple(sorted(
                (
                    str(tool_call.get("name") or ""),
                    json.dumps(tool_call.get("arguments") or {}, sort_keys=True, default=str),
                )
                for tool_call in response.tool_calls
            ))
            if signature == last_signature:
                repeats += 1
            else:
                repeats = 0
                last_signature = signature
            if repeats >= 2:
                return await context.final_answer("repeated_tool_calls")
            tool_calls = [
                ToolCall(
                    call_id=str(tool_call.get("id") or f"{context.run_id}-{index}"),
                    name=str(tool_call.get("name") or ""),
                    arguments=dict(tool_call.get("arguments") or {}),
                )
                for tool_call in response.tool_calls
            ]
            await context.execute_tools(tool_calls)
        return await context.final_answer("step_budget")

    async def run(self, context: RunContext) -> TaskResult:
        result = await self.answer(context)
        if isinstance(result, TaskResult):
            return result
        return context.finish(result)
