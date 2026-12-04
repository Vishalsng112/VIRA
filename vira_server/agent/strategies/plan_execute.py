"""Structured plan-and-execute strategy."""

from __future__ import annotations

from dataclasses import dataclass

from vira_server.agent.contracts import Plan, PlanStep, TaskResult
from vira_server.agent.planner import PlanError, Planner
from vira_server.agent.run_context import RunContext
from vira_server.agent.strategies.strategy import Strategy
from vira_server.integrations.contracts import (
    LLMMessage,
    LLMResponse,
    LLMRole,
)
from vira_server.tools.contracts import ToolCall


@dataclass(frozen=True)
class StepOutcome:
    ok: bool
    text: str = ""
    error: str = ""


class PlanExecuteStrategy(Strategy):
    name = "plan_execute"
    use_tools = True
    max_replans = 1

    async def run(self, context: RunContext) -> TaskResult:
        planner = Planner(
            context.runtime.provider,
            context.runtime.tools.registry.list_tools(),
        )
        plan = await planner.create(
            context.definition,
            context.request,
            context=context.messages[0].content if context.messages else "",
        )
        context.persist_plan(plan)
        replans = 0
        while True:
            try:
                steps = planner.ordered_steps(plan)
            except PlanError as exc:
                plan = planner.fallback(
                    context.request.message,
                    context.definition.tools,
                )
                context.persist_plan(plan)
                steps = planner.ordered_steps(plan)
                context.record_replan(plan, str(exc))
            failed: PlanStep | None = None
            reason = ""
            last_text = ""
            for step in steps:
                if context.should_cancel():
                    return context.cancelled()
                context.record_step_start(plan, step)
                outcome = await self._run_step(context, step)
                context.record_step_finish(
                    plan,
                    step,
                    ok=outcome.ok,
                    result=outcome.text,
                    error=outcome.error,
                )
                context.record_checkpoint(
                    f"plan.step.{'completed' if outcome.ok else 'failed'}")
                if outcome.ok:
                    last_text = outcome.text or last_text
                else:
                    failed = step
                    reason = outcome.error or "step failed"
                    break
            if failed is None:
                if not last_text:
                    return context.fail("plan produced no final answer")
                return context.finish(LLMResponse(
                    text=last_text,
                    model=context.runtime._model(context.definition),
                ))
            if replans >= self.max_replans:
                return context.fail(reason)
            replans += 1
            observations = [
                f"{step.step_id} ({step.status}): {step.result or step.error}"
                for step in plan.steps
            ]
            plan = await planner.create(
                context.definition,
                context.request,
                previous=plan,
                observations=observations,
                reason=reason,
                context=context.messages[0].content if context.messages else "",
            )
            context.record_replan(plan, reason)
            context.persist_plan(plan)

    async def _run_step(self, context: RunContext, step: PlanStep) -> StepOutcome:
        context.messages.append(LLMMessage(
            role=LLMRole.SYSTEM,
            content=(
                f"Execute plan step {step.step_id}: {step.goal}\n"
                f"Acceptance: {step.acceptance or 'complete the step'}\n"
                "Use only the tools allowed for this step. "
                "Return the step result and do not claim completion of later steps."
            ),
        ))
        limit = max(1, context.definition.max_steps)
        while context.model_calls < limit:
            response = await context.call_model()
            if not response.tool_calls or not context.use_tools:
                return StepOutcome(ok=True, text=response.text)
            calls = [
                ToolCall(
                    call_id=str(call.get("id") or f"{context.run_id}-{context.model_calls}"),
                    name=str(call.get("name") or ""),
                    arguments=dict(call.get("arguments") or {}),
                )
                for call in response.tool_calls
            ]
            results = await context.execute_tools(calls)
            errors = [
                result.envelope.error.message
                for result in results
                if not result.envelope.ok and result.envelope.error
            ]
            if errors:
                return StepOutcome(
                    ok=False,
                    text=response.text,
                    error="; ".join(errors),
                )
        return StepOutcome(ok=False, error="step budget exhausted")
