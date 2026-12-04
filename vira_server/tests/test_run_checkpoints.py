"""Run checkpoint and step-branching tests."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from vira_server.agent.contracts import RunStatus, TaskRequest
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


class CapturingProvider:
    def __init__(self) -> None:
        self.requests = []

    async def chat(self, request):
        self.requests.append(request)
        return LLMResponse(text=f"Echo: {request.messages[-1].content}", model="fake")


class RunCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        database = database_from_settings(self.settings)
        ownership = build_ownership_registry()
        self.store = AgentStore(database, ownership)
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
        tools = ToolExecutor(
            build_builtin_registry(),
            security,
            ToolCallStore(database, ownership),
        )
        self.provider = CapturingProvider()
        self.runtime = AgentRuntime(
            self.store, tools, self.provider, settings=self.settings)
        self.agents = AgentService(self.store, self.runtime, self.settings)

    def tearDown(self):
        self.tmp.cleanup()

    def test_run_records_checkpoints(self):
        run = asyncio.run(self.agents.run(
            "assistant",
            TaskRequest(
                message="hello",
                user_id=1,
                principal=self.principal,
                conversation_id="checkpoint-conversation",
            ),
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        checkpoints = self.store.list_checkpoints(run.run_id)
        self.assertGreaterEqual(len(checkpoints), 3)
        self.assertEqual(checkpoints[0].reason, "context.ready")
        self.assertIn("model.response", {item.reason for item in checkpoints})
        self.assertEqual(checkpoints[-1].reason, "run.finished")
        self.assertTrue(checkpoints[0].messages)

    def test_branch_from_checkpoint_creates_sibling_run(self):
        original = asyncio.run(self.agents.run(
            "assistant",
            TaskRequest(
                message="original task",
                user_id=1,
                principal=self.principal,
                conversation_id="branch-conversation",
            ),
        ))
        checkpoint = next(
            item for item in self.store.list_checkpoints(original.run_id)
            if item.reason == "model.response"
        )
        branched = asyncio.run(self.agents.branch_from_checkpoint(
            original.run_id,
            checkpoint.checkpoint_id,
            1,
            "branch task",
            principal=self.principal,
        ))
        self.assertEqual(branched.status, RunStatus.SUCCEEDED)
        self.assertEqual(branched.checkpoint_id, checkpoint.checkpoint_id)
        self.assertEqual(branched.branch_of_run_id, original.run_id)
        request = self.provider.requests[-1]
        contents = [message.content for message in request.messages]
        self.assertIn("original task", contents)
        self.assertIn("branch task", contents)

    def test_branch_requires_a_message(self):
        original = asyncio.run(self.agents.run(
            "assistant",
            TaskRequest(
                message="original",
                user_id=1,
                principal=self.principal,
            ),
        ))
        checkpoint = self.store.list_checkpoints(original.run_id)[0]
        from vira_server.core.contracts import ValidationError
        with self.assertRaises(ValidationError):
            asyncio.run(self.agents.branch_from_checkpoint(
                original.run_id,
                checkpoint.checkpoint_id,
                1,
                " ",
                principal=self.principal,
            ))


if __name__ == "__main__":
    unittest.main()
