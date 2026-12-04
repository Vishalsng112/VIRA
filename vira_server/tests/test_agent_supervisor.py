"""Supervisor routing, limits and merge tests."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from vira_server.agent.contracts import (
    AgentDefinitionCreate,
    RunStatus,
    TaskRequest,
)
from vira_server.agent.runtime import AgentRuntime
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
from vira_server.security.store import ApprovalStore, GrantStore
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.packs import build_builtin_registry
from vira_server.tools.store import ToolCallStore


class EchoProvider:
    async def chat(self, request):
        return LLMResponse(
            text=f"Echo: {request.messages[-1].content}",
            model="echo",
        )


class SupervisorTests(unittest.TestCase):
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
        security = SecurityService(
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
        )
        self.store = AgentStore(database, ownership)
        tools = ToolExecutor(
            build_builtin_registry(),
            security,
            ToolCallStore(database, ownership),
        )
        runtime = AgentRuntime(
            self.store,
            tools,
            EchoProvider(),
            settings=self.settings,
        )
        self.agents = AgentService(self.store, runtime, self.settings)

    def tearDown(self):
        self.tmp.cleanup()

    def _agent(self, name, description, mode="subagent", strategy="react"):
        return self.agents.create_agent(AgentDefinitionCreate(
            name=name,
            description=description,
            prompt=f"You are {name}.",
            mode=mode,
            strategy=strategy,
            max_steps=4,
        ), user_id=1)

    def test_routes_and_merges_subagent_results(self):
        self._agent("alpha", "Alpha specialist for alpha tasks")
        self._agent("beta", "Beta specialist for beta tasks")
        self.agents.list_definitions()
        run = asyncio.run(self.agents.run(
            "supervisor",
            TaskRequest(message="alpha and beta work", user_id=1),
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        self.assertIn("### alpha", run.result)
        self.assertIn("### beta", run.result)
        events = [
            event.event_type
            for event in self.agents.list_events(run.run_id)
        ]
        self.assertIn("supervisor.route", events)
        self.assertIn("supervisor.result", events)
        children = [
            child for child in self.store.list_runs(1)
            if child.parent_run_id == run.run_id
        ]
        self.assertEqual({child.agent_id for child in children}, {"alpha", "beta"})

    def test_child_limit_is_enforced(self):
        for index in range(6):
            self._agent(f"agent{index}", "common specialist work")
        self.agents.list_definitions()
        run = asyncio.run(self.agents.run(
            "supervisor",
            TaskRequest(message="common specialist work", user_id=1),
        ))
        children = [
            child for child in self.store.list_runs(1)
            if child.parent_run_id == run.run_id
        ]
        self.assertLessEqual(
            len(children),
            self.settings.agent_max_subagents_per_run,
        )


if __name__ == "__main__":
    unittest.main()
