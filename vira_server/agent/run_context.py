"""Shared state and core operations for one agent run."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any

from vira_server.agent.selection import SelectionDecision
from vira_server.agent.contracts import (
    AgentDefinition,
    Plan,
    PlanStep,
    Reflection,
    ReviewResult,
    RunCheckpoint,
    RunStatus,
    TaskRequest,
    TaskResult,
    TaskStep,
)
from vira_server.integrations.contracts import (
    LLMMessage,
    LLMRequest,
    LLMResponse,
    LLMRole,
)
from vira_server.platform.clock import iso_now
from vira_server.tools.contracts import (
    ToolCall,
    ToolContext,
    ToolEnvelope,
    ToolError,
    ToolResult,
)


class RunContext:
    """Owns the model/tool loop state without owning the loop itself."""

    def __init__(self, runtime: Any, definition: AgentDefinition,
                 request: TaskRequest, strategy: str,
                 use_tools: bool) -> None:
        self.runtime = runtime
        self.definition = definition
        self.request = request
        self.run_id = request.run_id or ""
        self.strategy = strategy
        self.use_tools = use_tools
        self.messages: list = []
        self.steps: list[TaskStep] = []
        self.tool_specs: list = []
        self.model_calls = 0
        self.last_response: LLMResponse | None = None

    async def start(self) -> "RunContext":
        runtime = self.runtime
        lessons = (
            [
                lesson.content
                for lesson in runtime.store.list_lessons(
                    self.request.user_id or 0, 5
                )
            ]
            if self.request.user_id
            else []
        )
        knowledge = runtime._knowledge_lines(self.definition, self.request)
        self.messages = runtime.context.assemble(
            self.definition,
            self.request.message,
            history=list(self.request.history),
            knowledge=knowledge,
            lessons=lessons,
        )
        runtime.store.update_run(self.run_id, RunStatus.RUNNING)
        runtime.store.append_event(self.run_id, "run.started", {
            "agent": self.definition.name,
            "strategy": self.strategy,
        })
        runtime.store.append_event(self.run_id, "context.assembled", {
            "knowledge": len(knowledge),
            "lessons": len(lessons),
            "messages": len(self.messages),
        })
        self.record_checkpoint("context.ready")
        runtime.store.append_message(self.run_id, "user", self.request.message)
        self.tool_specs = runtime._tool_specs() if self.use_tools else []
        return self

    def persist_plan(self, plan: Plan) -> Plan:
        self.runtime.store.save_plan(plan)
        self.runtime.store.append_event(self.run_id, "run.plan", {
            "revision": plan.revision,
            "source": plan.source,
            "plan": plan.model_dump(mode="json"),
        })
        return plan

    def record_step_start(self, plan: Plan, step: PlanStep) -> None:
        self.runtime.store.update_plan_step(
            plan.plan_id, step.step_id, status="running")
        self.runtime.store.append_event(self.run_id, "plan.step.started", {
            "plan_id": plan.plan_id,
            "revision": plan.revision,
            "step_id": step.step_id,
            "goal": step.goal,
        })

    def record_step_finish(self, plan: Plan, step: PlanStep, *,
                           ok: bool, result: str = "",
                           error: str = "") -> None:
        status = "completed" if ok else "failed"
        self.runtime.store.update_plan_step(
            plan.plan_id,
            step.step_id,
            status=status,
            result=result,
            error=error,
        )
        self.runtime.store.append_event(self.run_id, "plan.step.finished", {
            "plan_id": plan.plan_id,
            "revision": plan.revision,
            "step_id": step.step_id,
            "status": status,
            "result": result,
            "error": error,
        })

    def record_checkpoint(self, reason: str, step_index: int | None = None) -> RunCheckpoint:
        checkpoint = RunCheckpoint(
            checkpoint_id=f"{self.run_id}-{reason}-{uuid.uuid4()}",
            run_id=self.run_id,
            conversation_id=self.request.conversation_id or "",
            branch_id=str((self.request.metadata or {}).get("branch_id") or ""),
            step_index=(
                step_index if step_index is not None
                else self.model_calls + len(self.steps)
            ),
            reason=reason,
            strategy=self.strategy,
            messages=list(self.messages),
            steps=list(self.steps),
            plan=self.runtime.store.latest_plan(self.run_id),
            metadata={
                "model_calls": self.model_calls,
                "tool_calls": len(self.steps),
                "checkpoint_reason": reason,
            },
            created_at=iso_now(),
        )
        self.runtime.store.save_checkpoint(checkpoint)
        self.runtime.store.append_event(self.run_id, "run.checkpoint", {
            "checkpoint_id": checkpoint.checkpoint_id,
            "step_index": checkpoint.step_index,
            "reason": checkpoint.reason,
            "strategy": checkpoint.strategy,
        })
        return checkpoint

    def record_strategy_decision(self, decision: SelectionDecision) -> None:
        self.runtime.store.append_event(
            self.run_id,
            "run.strategy",
            decision.model_dump(mode="json"),
        )

    def record_supervisor_route(self, candidates) -> None:
        self.runtime.store.append_event(self.run_id, "supervisor.route", {
            "candidates": [
                {
                    "agent_id": item.definition.name,
                    "score": item.score,
                    "reason": item.reason,
                }
                for item in candidates
            ],
        })

    def record_supervisor_result(self, results) -> None:
        self.runtime.store.append_event(self.run_id, "supervisor.result", {
            "results": [
                {
                    "agent_id": candidate.definition.name,
                    "run_id": run.run_id if run else "",
                    "status": run.status.value if run else "unavailable",
                    "result": run.result if run else "",
                    "error": run.error if run else "",
                }
                for candidate, run in results
            ],
        })

    async def run_subagent(self, agent_id: str, message: str):
        runner = getattr(self.runtime, "subagent_runner", None)
        if not callable(runner):
            return None
        return await runner(
            self.run_id,
            agent_id,
            message,
            self.request.user_id or 0,
            self.request.principal,
        )

    def record_reflection(self, reflection: Reflection) -> Reflection:
        self.runtime.store.save_reflection(reflection)
        self.runtime.store.append_event(self.run_id, "run.reflection", {
            "reflection_id": reflection.reflection_id,
            "attempt": reflection.attempt,
            "failure": reflection.failure,
            "lesson": reflection.lesson,
            "source": reflection.source,
        })
        return reflection

    def record_replan(self, plan: Plan, reason: str) -> None:
        self.runtime.store.append_event(self.run_id, "run.replan", {
            "plan_id": plan.plan_id,
            "revision": plan.revision,
            "reason": reason,
        })

    def record_review(self, review: ReviewResult) -> ReviewResult:
        self.runtime.store.save_review(review)
        self.runtime.store.append_event(self.run_id, "run.review", {
            "review_id": review.review_id,
            "attempt": review.attempt,
            "passed": review.passed,
            "issues": list(review.issues),
            "required_fixes": list(review.required_fixes),
            "source": review.source,
            "summary": review.summary,
        })
        return review

    def should_cancel(self) -> bool:
        return self.runtime.store.is_cancel_requested(self.run_id)

    def cancelled(self) -> TaskResult:
        self.runtime.store.update_run(self.run_id, RunStatus.CANCELLED)
        self.runtime.store.append_event(self.run_id, "run.cancelled", {})
        self.record_checkpoint("run.cancelled")
        self.runtime._metric("cancelled")
        return TaskResult(text="", steps=self.steps, stopped="cancelled")

    async def call_model(self) -> LLMResponse:
        self.model_calls += 1
        response = await self.runtime.provider.chat(LLMRequest(
            model=self.runtime._model(self.definition),
            messages=self.messages,
            tools=self.tool_specs,
            max_tokens=self.definition.max_tokens or 4096,
        ))
        self.last_response = response
        self.runtime.store.append_event(self.run_id, "llm.response", {
            "text": response.text,
            "tool_calls": response.tool_calls,
            "model": response.model,
            "provider": response.provider,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
        })
        self.record_checkpoint("model.response")
        return response

    def finish(
        self,
        response: LLMResponse,
        *,
        stopped: str = "final",
        metadata: dict[str, Any] | None = None,
    ) -> TaskResult:
        store = self.runtime.store
        store.update_run(
            self.run_id,
            RunStatus.SUCCEEDED,
            result=response.text,
        )
        store.append_message(self.run_id, "assistant", response.text)
        event: dict[str, Any] = {"text": response.text}
        if metadata:
            event["partial"] = bool(metadata.get("partial"))
            event["reason"] = str(metadata.get("reason") or "")
        store.append_event(self.run_id, "run.finished", event)
        self.record_checkpoint("run.finished")
        self.runtime._metric("succeeded")
        return TaskResult(
            text=response.text,
            steps=self.steps,
            stopped=stopped,
            metadata=metadata or {},
        )

    async def final_answer(self, reason: str) -> TaskResult:
        self.tool_specs = []
        self.messages.append(LLMMessage(
            role=LLMRole.SYSTEM,
            content=(
                "Tool use is now closed. Do not request tools. "
                "Give the best final answer using the results you already have, "
                "and state clearly what remains incomplete."
            ),
        ))
        try:
            response = await self.call_model()
        except Exception:
            return self.budget_exhausted()
        if response.tool_calls:
            return self.budget_exhausted()
        return self.finish(
            response,
            stopped="budget_exhausted",
            metadata={"partial": True, "reason": reason},
        )

    def fail(self, error: str) -> TaskResult:
        self.runtime.store.update_run(
            self.run_id,
            RunStatus.FAILED,
            error=error,
        )
        self.runtime.store.append_event(
            self.run_id,
            "run.failed",
            {"error": error},
        )
        self.record_checkpoint("run.failed")
        self.runtime._metric("failed")
        return TaskResult(
            text="",
            steps=self.steps,
            stopped="failed",
            metadata={"error": error},
        )

    def budget_exhausted(self) -> TaskResult:
        evidence = [
            f"- {step.tool}: {step.error or step.output[:300]}"
            for step in self.steps[-5:]
            if step.tool
        ]
        text = (
            self.last_response.text.strip()
            if self.last_response is not None else ""
        )
        if not text and evidence:
            text = (
                "Partial result after the step budget was exhausted:\n"
                + "\n".join(evidence)
            )
        if not text:
            return self.max_steps()
        self.runtime.store.update_run(
            self.run_id,
            RunStatus.SUCCEEDED,
            result=text,
        )
        self.runtime.store.append_message(self.run_id, "assistant", text)
        self.runtime.store.append_event(self.run_id, "run.finished", {
            "text": text,
            "partial": True,
            "reason": "budget_exhausted",
        })
        self.record_checkpoint("run.budget_exhausted")
        self.runtime._metric("succeeded")
        return TaskResult(
            text=text,
            steps=self.steps,
            stopped="budget_exhausted",
            metadata={
                "partial": True,
                "reason": "budget_exhausted",
            },
        )

    def max_steps(self) -> TaskResult:
        error = "maximum steps reached"
        self.runtime.store.update_run(
            self.run_id,
            RunStatus.FAILED,
            error=error,
        )
        self.runtime.store.append_event(
            self.run_id,
            "run.failed",
            {"error": error},
        )
        self.record_checkpoint("run.max_steps")
        self.runtime._metric("failed")
        return TaskResult(
            text="",
            steps=self.steps,
            stopped="max_steps",
            metadata={"error": error},
        )

    async def execute_tools(self, tool_calls: list[ToolCall]) -> list:
        runtime = self.runtime
        results = await runtime.tools.execute_many(
            tool_calls,
            self._tool_context(),
        )
        final_results = []
        for call, result in zip(tool_calls, results.results):
            if self._approval_required(result):
                result = await self._resolve_approval(call, result)
            final_results.append(result)
            output = ""
            if result.envelope.ok:
                output = runtime._truncate(json.dumps(
                    result.envelope.data,
                    default=str,
                ))
            step = TaskStep(
                index=len(self.steps),
                tool=call.name,
                input=call.arguments,
                output=output,
                error=(
                    result.envelope.error.message
                    if result.envelope.error else ""
                ),
            )
            self.steps.append(step)
            runtime.store.append_event(self.run_id, "tool.call", {
                "tool": step.tool,
                "call_id": result.call_id,
                "input": step.input,
                "output": step.output,
                "ok": result.envelope.ok,
                "error": step.error,
            })
            self.messages.append(LLMMessage(
                role=LLMRole.TOOL,
                name=call.name,
                tool_call_id=result.call_id,
                content=runtime._truncate(json.dumps(
                    result.envelope.model_dump(mode="json"),
                    default=str,
                )),
            ))
        self.messages = runtime.context.compact(self.messages)
        self.record_checkpoint("tool.batch")
        return final_results

    def _tool_context(self, approval_id: str | None = None) -> ToolContext:
        return ToolContext(
            principal=self.request.principal,
            user_id=self.request.user_id,
            run_id=self.run_id,
            policy_name=self.definition.policy,
            workspace=(self.request.metadata or {}).get("workspace"),
            organization_id=(self.request.metadata or {}).get("organization_id"),
            approval_id=approval_id,
        )

    @staticmethod
    def _approval_required(result) -> bool:
        error = result.envelope.error
        return bool(error and error.code == "tool.approval_required")

    async def _resolve_approval(self, call: ToolCall, result):
        details = result.envelope.error.details or {}
        approval_id = str(details.get("approval_id") or "")
        if not approval_id:
            return result
        self.runtime.store.append_event(self.run_id, "approval_required", {
            "approval_id": approval_id,
            "run_id": self.run_id,
            "tool": call.name,
            "action": "execute",
            "resource": call.name,
            "reason": result.envelope.error.message,
            "arguments": call.arguments,
        })
        approved = await self._wait_for_approval(approval_id)
        self.runtime.store.append_event(self.run_id, "approval_resolved", {
            "approval_id": approval_id,
            "approved": approved,
        })
        if not approved:
            return ToolResult(
                call_id=call.call_id,
                envelope=ToolEnvelope(
                    ok=False,
                    error=ToolError(
                        code="tool.approval_denied",
                        message="tool approval was denied or expired",
                    ),
                ),
            )
        retry_call = call.model_copy(update={
            "call_id": f"{call.call_id}-approval",
        })
        retried = await self.runtime.tools.execute_many(
            [retry_call],
            self._tool_context(approval_id),
        )
        return retried.results[0].model_copy(update={
            "call_id": call.call_id,
        })

    async def _wait_for_approval(self, approval_id: str) -> bool:
        security = self.runtime.tools.security
        timeout = max(
            5.0,
            min(110.0, self.runtime.settings.agent_run_timeout_seconds - 5),
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.should_cancel():
                return False
            approval = security.get_approval(approval_id)
            if approval is None:
                return False
            if approval.status == "approved":
                return True
            if approval.status in {"denied", "consumed", "expired"}:
                return False
            await asyncio.sleep(0.25)
        return False
