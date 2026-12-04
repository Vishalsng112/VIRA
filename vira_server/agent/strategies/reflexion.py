"""Failure reflection followed by one bounded retry."""

from __future__ import annotations

from vira_server.agent.contracts import TaskResult
from vira_server.agent.reflection import Reflector
from vira_server.agent.run_context import RunContext
from vira_server.agent.strategies.strategy import ToolLoopStrategy
from vira_server.integrations.contracts import LLMMessage, LLMResponse, LLMRole


class ReflexionStrategy(ToolLoopStrategy):
    name = "reflexion"
    max_retries = 1

    async def run(self, context: RunContext) -> TaskResult:
        response = await self.answer(context)
        first_error = self._failure(response, context.steps, 0)
        if not first_error:
            return context.finish(response) if isinstance(
                response, LLMResponse) else response
        if isinstance(response, TaskResult) and response.stopped == "cancelled":
            return response
        reflection = await Reflector(context.runtime.provider).create(
            context.definition,
            context.request,
            first_error,
            context.steps,
            attempt=1,
        )
        context.record_reflection(reflection)
        if self.max_retries < 1:
            return context.fail(first_error)
        context.messages.append(LLMMessage(
            role=LLMRole.SYSTEM,
            content=(
                "Reflection from the failed attempt:\n"
                f"{reflection.lesson}\n"
                "Use this correction for the next attempt."
            ),
        ))
        step_start = len(context.steps)
        repaired = await self.answer(context)
        second_error = self._failure(
            repaired, context.steps[step_start:], step_start)
        if second_error:
            return context.fail(second_error)
        if isinstance(repaired, LLMResponse):
            return context.finish(repaired)
        return repaired

    @staticmethod
    def _failure(response, steps, start: int) -> str:
        if isinstance(response, TaskResult):
            if response.stopped in {"cancelled", "budget_exhausted"}:
                return ""
            return str(response.metadata.get("error") or response.stopped)
        errors = [step.error for step in steps[start:] if step.error]
        if errors:
            return "; ".join(errors)
        if not response.text.strip():
            return "the answer is empty"
        return ""
