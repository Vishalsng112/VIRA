"""Deterministic native agent loop with context injection and strategies."""

from __future__ import annotations

import json
from typing import Any

from vira_server.agent.context import ContextAssembler
from vira_server.agent.contracts import (
    AgentDefinition,
    RunStatus,
    TaskRequest,
    TaskResult,
    TaskStep,
)
from vira_server.agent.store import AgentStore
from vira_server.agent.strategies import build_plan, normalize
from vira_server.integrations.contracts import (
    LLMMessage,
    LLMRequest,
    LLMResponse,
    LLMRole,
)
from vira_server.integrations.llm import EchoProvider
from vira_server.knowledge.contracts import KnowledgeQuery, KnowledgeScope
from vira_server.platform.metrics import MetricsService
from vira_server.platform.settings import ServerSettings
from vira_server.tools.contracts import ToolCall, ToolContext
from vira_server.tools.executor import ToolExecutor


class AgentRuntime:
    def __init__(
        self,
        store: AgentStore,
        tools: ToolExecutor,
        provider: Any | None = None,
        metrics: MetricsService | None = None,
        knowledge: Any | None = None,
        settings: ServerSettings | None = None,
    ) -> None:
        self.store = store
        self.tools = tools
        self.provider = provider or EchoProvider()
        self.metrics = metrics
        self.knowledge = knowledge
        self.settings = settings or ServerSettings()
        self.context = ContextAssembler(self.settings.agent_compaction_chars)

    async def execute(self, definition: AgentDefinition, request: TaskRequest) -> TaskResult:
        run_id = request.run_id or ""
        strategy = normalize(definition)
        lessons = [
            lesson.content for lesson in self.store.list_lessons(request.user_id or 0, 5)
        ] if request.user_id else []
        knowledge = self._knowledge_lines(definition, request)
        messages = self.context.assemble(
            definition,
            request.message,
            knowledge=knowledge,
            lessons=lessons,
        )
        steps: list[TaskStep] = []
        self.store.update_run(run_id, RunStatus.RUNNING)
        self.store.append_event(run_id, "run.started", {
            "agent": definition.name,
            "strategy": strategy,
        })
        self.store.append_event(run_id, "context.assembled", {
            "knowledge": len(knowledge),
            "lessons": len(lessons),
            "messages": len(messages),
        })
        self.store.append_message(run_id, "user", request.message)
        use_tools = strategy != "direct"
        tool_specs = self._tool_specs() if use_tools else []
        if strategy == "plan_execute":
            self.store.append_event(run_id, "run.plan", {
                "plan": build_plan(request.message, definition.tools),
            })
        for index in range(max(1, definition.max_steps)):
            if self.store.is_cancel_requested(run_id):
                self.store.update_run(run_id, RunStatus.CANCELLED)
                self.store.append_event(run_id, "run.cancelled", {})
                self._metric("cancelled")
                return TaskResult(text="", steps=steps, stopped="cancelled")
            response: LLMResponse = await self.provider.chat(LLMRequest(
                model=self._model(definition),
                messages=messages,
                tools=tool_specs,
                max_tokens=definition.max_tokens or 4096,
            ))
            self.store.append_event(run_id, "llm.response", {
                "text": response.text,
                "tool_calls": response.tool_calls,
            })
            if not response.tool_calls or not use_tools:
                self.store.update_run(run_id, RunStatus.SUCCEEDED, result=response.text)
                self.store.append_message(run_id, "assistant", response.text)
                self.store.append_event(run_id, "run.finished", {"text": response.text})
                if strategy == "review":
                    self.store.append_event(run_id, "run.review", {
                        "checks": ["answer_present", "tools_recorded"],
                    })
                self._metric("succeeded")
                return TaskResult(text=response.text, steps=steps, stopped="final")
            tool_calls = [
                ToolCall(
                    call_id=str(tool_call.get("id") or f"{run_id}-{index}"),
                    name=str(tool_call.get("name") or ""),
                    arguments=dict(tool_call.get("arguments") or {}),
                )
                for tool_call in response.tool_calls
            ]
            results = await self.tools.execute_many(
                tool_calls,
                ToolContext(
                    principal=request.principal,
                    user_id=request.user_id,
                    run_id=run_id,
                    policy_name=definition.policy,
                    workspace=(request.metadata or {}).get("workspace"),
                    organization_id=(request.metadata or {}).get("organization_id"),
                ),
            )
            for call, result in zip(tool_calls, results.results):
                output = ""
                if result.envelope.ok:
                    output = self._truncate(json.dumps(
                        result.envelope.data,
                        default=str,
                    ))
                step = TaskStep(
                    index=len(steps),
                    tool=call.name,
                    input=call.arguments,
                    output=output,
                    error=result.envelope.error.message if result.envelope.error else "",
                )
                steps.append(step)
                self.store.append_event(run_id, "tool.call", {
                    "tool": step.tool,
                    "ok": result.envelope.ok,
                    "error": step.error,
                })
                messages.append(LLMMessage(
                    role=LLMRole.TOOL,
                    name=call.name,
                    tool_call_id=result.call_id,
                    content=self._truncate(json.dumps(
                        result.envelope.model_dump(mode="json"),
                        default=str,
                    )),
                ))
            messages = self.context.compact(messages)
        error = "maximum steps reached"
        self.store.update_run(run_id, RunStatus.FAILED, error=error)
        self.store.append_event(run_id, "run.failed", {"error": error})
        self._metric("failed")
        return TaskResult(text="", steps=steps, stopped="max_steps", metadata={"error": error})

    def _model(self, definition: AgentDefinition) -> str:
        if definition.model:
            return definition.model
        resolver = getattr(self.provider, "default_model", None)
        if callable(resolver):
            return str(resolver())
        return "echo"

    def _knowledge_lines(self, definition: AgentDefinition, request: TaskRequest) -> list[str]:
        if self.knowledge is None or not request.user_id:
            return []
        try:
            results = self.knowledge.search(KnowledgeQuery(
                text=request.message,
                scopes=(KnowledgeScope.PERSONAL, KnowledgeScope.ORGANIZATION),
                user_id=request.user_id,
                organization_id=(request.metadata or {}).get("organization_id"),
                limit=6,
            ))
        except Exception:
            return []
        return [
            f"{result.item.title or result.item.content[:80]}: {result.excerpt}"
            for result in results[:6]
        ]

    def _tool_specs(self):
        from vira_server.tools.schemas import provider_schemas, describe_tools

        tools = [
            self.tools.registry.require(name)
            for name in self.tools.registry.names()
        ]
        specs = provider_schemas("openai", describe_tools(tools))
        from vira_server.integrations.contracts import LLMToolSpec

        return [
            LLMToolSpec(
                name=item["function"]["name"],
                description=item["function"]["description"],
                parameters=item["function"]["parameters"],
            )
            for item in specs
        ]

    def _truncate(self, value: str) -> str:
        limit = self.settings.agent_tool_result_max_chars
        if len(value) <= limit:
            return value
        return value[:limit] + "...[truncated]"

    def _metric(self, status: str) -> None:
        if self.metrics is not None:
            self.metrics.record_run(status)
