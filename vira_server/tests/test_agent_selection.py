"""Deterministic auto-strategy selection tests."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from vira_server.agent.contracts import (
    AgentDefinition,
    AgentDefinitionCreate,
    RunStatus,
    TaskRequest,
)
from vira_server.agent.runtime import AgentRuntime
from vira_server.agent.selection import select_strategy
from vira_server.agent.service import AgentService
from vira_server.agent.store import AgentStore
from vira_server.api.persistence import (
    apply_migrations,
    build_ownership_registry,
    database_from_settings,
)
from vira_server.identity.contracts import UserPrincipal
from vira_server.integrations.contracts import LLMResponse
from vira_server.platform.settings import ServerSettings
from vira_server.security.contracts import PolicyRule
from vira_server.security.policy import PolicyEngine
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore, PolicyRuleStore
from vira_server.tools.contracts import ToolMetadata
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.packs import build_builtin_registry
from vira_server.tools.store import ToolCallStore


WEB = ToolMetadata(
    name="web.search",
    title="Web search",
    description="Search the web for current information.",
)
DATABASE = ToolMetadata(
    name="database.query",
    title="Database query",
    description="Run a read-only database query.",
)
TOOLS = (WEB, DATABASE)


def agent(strategy: str = "auto", max_steps: int = 5) -> AgentDefinition:
    return AgentDefinition(
        name="selector",
        description="selection test",
        prompt="test",
        strategy=strategy,
        max_steps=max_steps,
    )


class SelectionTests(unittest.TestCase):
    def test_explicit_strategy_wins(self):
        decision = select_strategy(
            agent("direct"),
            TaskRequest(
                message="search the web and query the database",
                user_id=1,
            ),
            TOOLS,
        )
        self.assertEqual(decision.strategy, "direct")
        self.assertEqual(decision.source, "explicit")

    def test_simple_request_selects_direct(self):
        decision = select_strategy(
            agent(), TaskRequest(message="Hello there", user_id=1), TOOLS
        )
        self.assertEqual(decision.strategy, "direct")
        self.assertFalse(decision.signals.tool_need)

    def test_tool_need_selects_react(self):
        decision = select_strategy(
            agent(),
            TaskRequest(message="search the web for news", user_id=1),
            TOOLS,
        )
        self.assertEqual(decision.strategy, "react")
        self.assertTrue(decision.signals.tool_need)
        self.assertIn("web.search", decision.signals.matched_tools)

    def test_multi_domain_selects_plan_execute(self):
        decision = select_strategy(
            agent(),
            TaskRequest(
                message="search the web and query the database",
                user_id=1,
            ),
            TOOLS,
        )
        self.assertEqual(decision.strategy, "plan_execute")
        self.assertEqual(decision.signals.domains, 2)

    def test_supervisor_only_when_available_and_complex(self):
        request = TaskRequest(
            message=(
                "search the web, then query the database, "
                "then summarize the results"
            ),
            user_id=1,
        )
        without = select_strategy(agent(), request, TOOLS)
        with_supervisor = select_strategy(
            agent(), request, TOOLS, supervisor_available=True
        )
        self.assertEqual(without.strategy, "plan_execute")
        self.assertEqual(with_supervisor.strategy, "supervisor")

    def test_high_risk_selects_review(self):
        decision = select_strategy(
            agent(),
            TaskRequest(
                message="delete the production database",
                user_id=1,
            ),
            TOOLS,
        )
        self.assertEqual(decision.strategy, "review")
        self.assertEqual(decision.signals.risk, "high")

    def test_attachments_select_review(self):
        decision = select_strategy(
            agent(),
            TaskRequest(
                message="summarize this",
                user_id=1,
                metadata={"attachments": 1},
            ),
            TOOLS,
        )
        self.assertEqual(decision.strategy, "review")
        self.assertEqual(decision.signals.attachments, 1)

    def test_previous_failure_selects_reflexion(self):
        decision = select_strategy(
            agent(),
            TaskRequest(
                message="try again",
                user_id=1,
                metadata={"previous_failure": True},
            ),
            TOOLS,
        )
        self.assertEqual(decision.strategy, "reflexion")
        self.assertTrue(decision.signals.previous_failure)

    def test_budget_of_one_limits_selection(self):
        decision = select_strategy(
            agent(),
            TaskRequest(
                message="search the web",
                user_id=1,
                metadata={"remaining_budget": 1},
            ),
            TOOLS,
        )
        self.assertEqual(decision.strategy, "react")
        self.assertEqual(decision.signals.remaining_budget, 1)


class SelectionRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        database = database_from_settings(self.settings)
        ownership = build_ownership_registry()
        self.principal = UserPrincipal(
            user_id=1,
            public_id="public",
            username="admin",
            roles=("admin",),
        )
        self.security = SecurityService(
            PolicyEngine((
                PolicyRule(
                    rule_id="allow",
                    effect="allow",
                    capability="tool.execute",
                    resource_pattern="core.*",
                ),
            )),
            ApprovalStore(database, ownership),
            GrantStore(database, ownership),
            PolicyRuleStore(database, ownership),
        )
        self.store = AgentStore(database, ownership)
        tools = ToolExecutor(
            build_builtin_registry(),
            self.security,
            ToolCallStore(database, ownership),
        )
        self.runtime = AgentRuntime(
            self.store, tools, settings=self.settings)
        self.agents = AgentService(self.store, self.runtime, self.settings)

    def tearDown(self):
        self.tmp.cleanup()

    def test_auto_run_records_selected_strategy(self):
        self.agents.create_agent(AgentDefinitionCreate(
            name="auto-agent",
            description="auto selection",
            prompt="Answer simply.",
            strategy="auto",
            max_steps=4,
        ), user_id=1)
        run = asyncio.run(self.agents.run(
            "auto-agent",
            TaskRequest(
                message="Hello there",
                user_id=1,
                principal=self.principal,
            ),
        ))
        events = self.agents.list_events(run.run_id)
        selected = [
            event for event in events if event.event_type == "run.strategy"
        ]
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0].payload["strategy"], "direct")
        self.assertEqual(selected[0].payload["source"], "auto")

    def test_previous_conversation_failure_selects_reflexion(self):
        self.agents.create_agent(AgentDefinitionCreate(
            name="retry-agent",
            description="retry selection",
            prompt="Retry the request.",
            strategy="auto",
            max_steps=4,
        ), user_id=1)
        previous = self.store.create_run(
            "retry-agent", 1, "first attempt", "conversation-1"
        )
        self.store.update_run(
            previous.run_id,
            RunStatus.FAILED,
            error="failed",
        )
        run = asyncio.run(self.agents.run(
            "retry-agent",
            TaskRequest(
                message="Hello again",
                user_id=1,
                principal=self.principal,
                conversation_id="conversation-1",
            ),
        ))
        selected = [
            event for event in self.agents.list_events(run.run_id)
            if event.event_type == "run.strategy"
        ]
        self.assertEqual(selected[0].payload["strategy"], "reflexion")

    def test_tool_approval_is_awaited_and_retried(self):
        class ApprovalProvider:
            def __init__(self):
                self.calls = 0

            async def chat(self, request):
                self.calls += 1
                if self.calls == 1:
                    return LLMResponse(
                        text="",
                        model="fake",
                        tool_calls=[{
                            "id": "echo-1",
                            "name": "core.echo",
                            "arguments": {"text": "approved"},
                        }],
                    )
                return LLMResponse(text="finished", model="fake")

        self.security.add_rule(PolicyRule(
            rule_id="ask-echo",
            effect="ask",
            capability="tool.execute",
            resource_pattern="core.echo",
        ))
        self.agents.create_agent(AgentDefinitionCreate(
            name="approval-agent",
            description="approval test",
            prompt="Use the tool.",
            strategy="react",
            max_steps=3,
            tools=("core.echo",),
        ), user_id=1)
        self.runtime.provider = ApprovalProvider()

        async def scenario():
            task = asyncio.create_task(self.agents.run(
                "approval-agent",
                TaskRequest(
                    message="use the tool",
                    user_id=1,
                    principal=self.principal,
                ),
            ))
            approval_id = None
            for _ in range(100):
                runs = self.store.list_runs(1)
                if runs:
                    events = self.store.list_events(runs[0].run_id)
                    required = [
                        event for event in events
                        if event.event_type == "approval_required"
                    ]
                    if required:
                        approval_id = required[0].payload["approval_id"]
                        break
                await asyncio.sleep(0.01)
            self.assertIsNotNone(approval_id)
            self.assertTrue(self.security.approve(approval_id))
            return await task

        run = asyncio.run(scenario())
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        self.assertEqual(run.result, "finished")
        tool_events = [
            event for event in self.agents.list_events(run.run_id)
            if event.event_type == "tool.call"
        ]
        self.assertTrue(tool_events)
        self.assertTrue(tool_events[-1].payload["ok"])
        self.assertIn("approved", tool_events[-1].payload["output"])

    def test_budget_exhaustion_returns_partial_evidence(self):
        class ToolLoopProvider:
            async def chat(self, request):
                return LLMResponse(
                    text="",
                    model="fake",
                    tool_calls=[{
                        "id": "echo-1",
                        "name": "core.echo",
                        "arguments": {"text": "evidence"},
                    }],
                )

        self.agents.create_agent(AgentDefinitionCreate(
            name="budget-agent",
            description="budget test",
            prompt="Use the tool.",
            strategy="react",
            max_steps=1,
            tools=("core.echo",),
        ), user_id=1)
        self.runtime.provider = ToolLoopProvider()
        run = asyncio.run(self.agents.run(
            "budget-agent",
            TaskRequest(
                message="use the tool",
                user_id=1,
                principal=self.principal,
            ),
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        self.assertIn("Partial result", run.result)
        self.assertIn("core.echo", run.result)


if __name__ == "__main__":
    unittest.main()
