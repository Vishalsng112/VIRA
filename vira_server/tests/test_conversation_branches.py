"""Conversation graph, branching and history-context tests."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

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


class ConversationBranchTests(unittest.TestCase):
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

    def _conversation(self):
        conversation = self.store.create_conversation(1, "Graph")
        self.assertTrue(conversation.active_branch_id)
        return conversation

    def test_messages_form_a_parent_chain(self):
        conversation = self._conversation()
        user = self.store.add_conversation_message(
            conversation.conversation_id, "user", "hello")
        assistant = self.store.add_conversation_message(
            conversation.conversation_id, "assistant", "hi")
        self.assertEqual(user.parent_message_id, "")
        self.assertEqual(assistant.parent_message_id, user.message_id)
        self.assertEqual(user.branch_id, assistant.branch_id)
        active = self.store.get_conversation(conversation.conversation_id, 1)
        self.assertEqual(active.active_head_message_id, assistant.message_id)
        self.assertEqual(
            [message.message_id for message in self.store.list_conversation_messages(
                conversation.conversation_id)],
            [user.message_id, assistant.message_id],
        )

    def test_edit_creates_a_new_branch_and_preserves_old_branch(self):
        conversation = self._conversation()
        user = self.store.add_conversation_message(
            conversation.conversation_id, "user", "original")
        assistant = self.store.add_conversation_message(
            conversation.conversation_id, "assistant", "answer")
        revised = self.store.edit_conversation_message(
            conversation.conversation_id, 1, user.message_id, "edited")
        self.assertIsNotNone(revised)
        self.assertNotEqual(revised.branch_id, user.branch_id)
        self.assertEqual(revised.parent_message_id, "")
        self.assertEqual(revised.revision, 2)
        active = self.store.get_conversation(conversation.conversation_id, 1)
        self.assertEqual(active.active_head_message_id, revised.message_id)
        self.assertEqual(
            [message.content for message in self.store.list_conversation_messages(
                conversation.conversation_id)],
            ["edited"],
        )
        original_branch = self.store.list_conversation_messages(
            conversation.conversation_id, branch_id=user.branch_id)
        self.assertEqual(
            [message.content for message in original_branch],
            ["original", "answer"],
        )
        self.assertEqual(
            len(self.store.list_conversation_branches(conversation.conversation_id)),
            2,
        )
        self.assertIsNotNone(assistant)

    def test_revert_and_switch_branch(self):
        conversation = self._conversation()
        user = self.store.add_conversation_message(
            conversation.conversation_id, "user", "original")
        assistant = self.store.add_conversation_message(
            conversation.conversation_id, "assistant", "answer")
        revised = self.store.edit_conversation_message(
            conversation.conversation_id, 1, user.message_id, "edited")
        reverted = self.store.revert_conversation(
            conversation.conversation_id, 1, assistant.message_id)
        self.assertEqual(reverted.active_head_message_id, assistant.message_id)
        switched = self.store.switch_conversation_branch(
            conversation.conversation_id, 1, revised.branch_id)
        self.assertEqual(switched.active_head_message_id, revised.message_id)

    def test_fork_copies_path_into_new_conversation(self):
        conversation = self._conversation()
        user = self.store.add_conversation_message(
            conversation.conversation_id, "user", "hello")
        assistant = self.store.add_conversation_message(
            conversation.conversation_id, "assistant", "world")
        forked = self.store.fork_conversation(
            conversation.conversation_id, 1, assistant.message_id, "Forked")
        self.assertIsNotNone(forked)
        self.assertNotEqual(forked.conversation_id, conversation.conversation_id)
        self.assertEqual(forked.title, "Forked")
        self.assertEqual(
            [message.content for message in self.store.list_conversation_messages(
                forked.conversation_id)],
            ["hello", "world"],
        )
        self.assertEqual(
            len(self.store.list_conversation_branches(forked.conversation_id)),
            1,
        )

    def test_regenerate_creates_assistant_sibling_branch(self):
        conversation = self.store.create_conversation(1, "Regenerate")
        assistant = asyncio.run(self.agents.chat_conversation(
            conversation.conversation_id,
            1,
            "first",
            agent_id="assistant",
            principal=self.principal,
        ))
        regenerated = asyncio.run(self.agents.regenerate_conversation_message(
            conversation.conversation_id,
            1,
            assistant.message_id,
            agent_id="assistant",
            principal=self.principal,
        ))
        self.assertNotEqual(regenerated.message_id, assistant.message_id)
        self.assertNotEqual(regenerated.branch_id, assistant.branch_id)
        self.assertEqual(regenerated.parent_message_id, assistant.parent_message_id)
        active = self.store.list_conversation_messages(
            conversation.conversation_id)
        self.assertEqual(
            [message.content for message in active],
            ["first", "Echo: first"],
        )
        self.assertEqual(
            len(self.store.list_conversation_branches(
                conversation.conversation_id)),
            2,
        )

    def test_chat_run_receives_prior_conversation_history(self):
        conversation = self.store.create_conversation(1, "History")
        asyncio.run(self.agents.chat_conversation(
            conversation.conversation_id,
            1,
            "first",
            agent_id="assistant",
            principal=self.principal,
        ))
        asyncio.run(self.agents.chat_conversation(
            conversation.conversation_id,
            1,
            "second",
            agent_id="assistant",
            principal=self.principal,
        ))
        self.assertGreaterEqual(len(self.provider.requests), 2)
        second = self.provider.requests[-1]
        contents = [message.content for message in second.messages]
        self.assertIn("first", contents)
        self.assertIn("Echo: first", contents)
        self.assertIn("second", contents)


if __name__ == "__main__":
    unittest.main()
