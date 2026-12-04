"""Supervisor strategy for bounded subagent routing."""

from __future__ import annotations

from vira_server.agent.contracts import TaskResult
from vira_server.agent.run_context import RunContext
from vira_server.agent.selector import select
from vira_server.agent.strategies.react import ReactStrategy
from vira_server.agent.strategies.strategy import Strategy
from vira_server.integrations.contracts import LLMMessage, LLMResponse, LLMRole


class SupervisorStrategy(Strategy):
    name = "supervisor"
    use_tools = False

    async def run(self, context: RunContext) -> TaskResult:
        definitions = self._definitions(context)
        tools = tuple(context.runtime.tools.registry.list_tools())
        limit = context.runtime.settings.agent_max_subagents_per_run
        candidates = select(
            context.definition,
            context.request.message,
            definitions,
            tools,
            limit,
        )
        if not candidates:
            return await self._fallback(context)
        context.record_supervisor_route(candidates)
        results = []
        for candidate in candidates:
            run = await context.run_subagent(
                candidate.definition.name,
                context.request.message,
            )
            results.append((candidate, run))
        context.record_supervisor_result(results)
        if not any(run is not None for _, run in results):
            return await self._fallback(context)
        evidence = "\n\n".join(
            f"### {candidate.definition.name}\n"
            f"{run.result if run and run.result else (run.error if run else 'unavailable')}"
            for candidate, run in results
        )
        context.messages.append(LLMMessage(
            role=LLMRole.SYSTEM,
            content=(
                "You are the supervisor. Merge the specialist results below "
                "into one answer. Preserve attribution and do not invent facts.\n\n"
                f"{evidence}"
            ),
        ))
        response = await context.call_model()
        if not response.text.strip():
            response = LLMResponse(
                text=evidence,
                model=context.runtime._model(context.definition),
            )
        return context.finish(response)

    @staticmethod
    async def _fallback(context: RunContext) -> TaskResult:
        context.use_tools = True
        context.tool_specs = context.runtime._tool_specs()
        return await ReactStrategy().run(context)

    @staticmethod
    def _definitions(context: RunContext):
        provider = getattr(context.runtime, "definition_provider", None)
        if callable(provider):
            return provider()
        return context.runtime.store.list_definitions()
