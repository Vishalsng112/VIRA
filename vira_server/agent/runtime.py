"""Deterministic native agent loop with context injection and strategies."""

from __future__ import annotations

from typing import Any

from vira_server.agent.context import ContextAssembler
from vira_server.agent.contracts import (
    AgentDefinition,
    TaskRequest,
    TaskResult,
)
from vira_server.agent.run_context import RunContext
from vira_server.agent.selection import SelectionDecision, select_strategy
from vira_server.agent.strategies import resolve_name
from vira_server.agent.store import AgentStore
from vira_server.integrations.llm import EchoProvider
from vira_server.knowledge.contracts import KnowledgeQuery, KnowledgeScope
from vira_server.platform.metrics import MetricsService
from vira_server.platform.settings import ServerSettings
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
        decision = self._select_strategy(definition, request)
        strategy = resolve_name(decision.strategy)
        context = await RunContext(
            self,
            definition,
            request,
            strategy.name,
            strategy.use_tools,
        ).start()
        if decision.source == "auto":
            context.record_strategy_decision(decision)
        return await strategy.run(context)

    def _select_strategy(
        self,
        definition: AgentDefinition,
        request: TaskRequest,
    ) -> SelectionDecision:
        return select_strategy(
            definition,
            request,
            tuple(self.tools.registry.list_tools()),
            supervisor_available=self._supervisor_available(definition, request),
        )

    def _supervisor_available(
        self,
        definition: AgentDefinition,
        request: TaskRequest,
    ) -> bool:
        if definition.strategy == "supervisor":
            return False
        metadata = request.metadata or {}
        depth = int(metadata.get("depth", 0) or 0)
        if depth >= self.settings.agent_max_subagent_depth:
            return False
        provider = getattr(self, "definition_provider", None)
        if callable(provider):
            definitions = provider()
        else:
            definitions = self.store.list_definitions()
        return any(
            candidate.strategy == "supervisor"
            and not candidate.hidden
            and candidate.name != definition.name
            for candidate in definitions
        )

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
                is_admin=bool(getattr(request.principal, "is_admin", False)),
                limit=12,
            ))
        except Exception:
            return []
        budget = int(getattr(
            getattr(self.settings, "knowledge", None), "context_chars", 4000))
        lines: list[str] = []
        seen: set[str] = set()
        used = 0
        for result in results:
            if result.item.item_id in seen:
                continue
            line = (
                f"{result.item.title or result.item.content[:80]}: "
                f"{result.excerpt}"
            )
            if used + len(line) > budget:
                break
            seen.add(result.item.item_id)
            lines.append(line)
            used += len(line)
        return lines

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
