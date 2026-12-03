"""Layer 1: agent permission decisions and interactive approvals."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from vira.agent.profiles.loader import parse_definition
from vira.agent.native_loop import NativeLoop, NativeLoopConfig
from vira.agent.runtime.runtime import AgentRuntime
from vira.identity.auth import auth, database
from vira.integrations.llm.contracts import ChatResponse, ToolCall
from vira.security import approvals, grants
from vira.security.policy import Decision, PolicyDecision
from vira.tools import ToolContext
from vira.tools.core.executor import ToolExecutor
from vira.tools.core.registry import ToolRegistry
from vira.tools.packs.workspace.tools import WriteFileTool


class _AllowAll:
    def authorize(self, permission: str) -> bool:
        return True


DEFINITION = """---
name: writer
description: Writes files after approval.
policy: chat
expose: [workspace.write_file]
---
Write carefully.
"""


class ApprovalStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old_path = database.DB_PATH
        old_url = database.DATABASE_URL
        database.DB_PATH = Path(self.tmp.name) / "approvals.sqlite3"
        database.DATABASE_URL = ""
        self.addCleanup(setattr, database, "DB_PATH", old_path)
        self.addCleanup(setattr, database, "DATABASE_URL", old_url)
        database.init_db()
        auth.create_admin("approver", "approvepass1")
        self.user_id = 1
        self.workspace = Path(self.tmp.name) / "workspace"
        self.workspace.mkdir()

    def test_migration_links_runs_to_approvals(self):
        with database.get_connection() as conn:
            for table in ("agent_runs", "incognito_runs"):
                columns = {row["name"] for row in conn.execute(
                    f"PRAGMA table_info({table})")}
                self.assertIn("approval_id", columns, table)

    def test_consume_is_exact_and_single_use(self):
        arguments = {"path": "src/a.py", "content": "x"}
        request = approvals.request_approval(
            "workspace.write_file", "write", arguments,
            user_id=self.user_id, reason="test", ttl_minutes=5)
        self.assertIsNone(approvals.consume(
            request["id"], self.user_id, "workspace.write_file", "write", arguments))
        approvals.decide(request["id"], True, self.user_id)
        consumed = approvals.consume(
            request["id"], self.user_id, "workspace.write_file", "write", arguments)
        self.assertEqual(consumed["id"], request["id"])
        self.assertIsNone(approvals.consume(
            request["id"], self.user_id, "workspace.write_file", "write", arguments))
        # Wrong user and wrong arguments cannot reuse an approved request.
        other = approvals.request_approval(
            "workspace.write_file", "write", arguments,
            user_id=self.user_id, ttl_minutes=5)
        approvals.decide(other["id"], True, self.user_id)
        self.assertIsNone(approvals.consume(
            other["id"], 99, "workspace.write_file", "write", arguments))
        self.assertIsNone(approvals.consume(
            other["id"], self.user_id, "workspace.write_file", "write",
            {"path": "src/b.py"}))

    def test_set_run_approval_updates_the_run(self):
        conversation = database.create_conversation(self.user_id, "Approval")
        message = database.append_message(
            conversation, self.user_id, "user", "write a file")
        run_id = database.create_run(
            conversation, self.user_id, message["id"], "writer", "corr")
        self.assertTrue(database.set_run_approval(run_id, "apr-1", "awaiting_approval"))
        run = database.get_run(run_id, self.user_id)
        self.assertEqual(run["approval_id"], "apr-1")
        self.assertEqual(run["status"], "awaiting_approval")
        self.assertTrue(database.set_run_approval(run_id, None, "running"))
        run = database.get_run(run_id, self.user_id)
        self.assertIsNone(run["approval_id"])
        self.assertEqual(run["status"], "running")

    def test_executor_accepts_one_approved_call(self):
        registry = ToolRegistry([WriteFileTool()])
        executor = ToolExecutor(
            registry, approval_config={"enabled": True})
        arguments = {"path": "note.txt", "content": "hello"}
        request = approvals.request_approval(
            "workspace.write_file", "write", arguments,
            user_id=self.user_id, ttl_minutes=5)
        approvals.decide(request["id"], True, self.user_id)
        import vira.tools.core.context as tool_context
        token = tool_context.workspace.set(str(self.workspace))
        self.addCleanup(tool_context.workspace.reset, token)

        result = asyncio.run(executor.execute(
            "workspace.write_file", agent_id="agent",
            caller_user_id=self.user_id, approval_id=request["id"], **arguments))
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertEqual((self.workspace / "note.txt").read_text(), "hello")

        again = asyncio.run(executor.execute(
            "workspace.write_file", agent_id="agent",
            caller_user_id=self.user_id, approval_id=request["id"], **arguments))
        self.assertTrue(again.is_error)
        self.assertIn("APPROVAL_INVALID", again.content[0].text)

    def test_executor_reuses_approval_for_same_run(self):
        registry = ToolRegistry([WriteFileTool()])
        executor = ToolExecutor(
            registry, approval_config={"enabled": True})
        arguments = {"path": "note.txt", "content": "hello"}
        request = approvals.request_approval(
            "workspace.write_file", "write", arguments,
            user_id=self.user_id, run_id="run-a", ttl_minutes=5)
        approvals.decide(request["id"], True, self.user_id)
        import vira.tools.core.context as tool_context
        workspace = tool_context.workspace.set(str(self.workspace))
        run = tool_context.run_id.set("run-a")
        self.addCleanup(tool_context.workspace.reset, workspace)
        self.addCleanup(tool_context.run_id.reset, run)

        for _ in range(2):
            result = asyncio.run(executor.execute(
                "workspace.write_file", agent_id="agent",
                caller_user_id=self.user_id, approval_id=request["id"],
                **arguments))
            self.assertFalse(result.is_error, result.content[0].text)
        self.assertEqual((self.workspace / "note.txt").read_text(), "hello")


class _ChatRuntime:
    """Scripted chat plus the real approval gate, no LLM."""

    def __init__(self, turns, executor, user_id, approve=True):
        self.turns = list(turns)
        self.executor = executor
        self.user_id = user_id
        self.approve = approve
        self.tool_calls = []
        self.events = []
        self.approval_waits = 0
        self.proactive_requests = []

    async def chat_llm(self, **kwargs):
        return self.turns.pop(0)

    async def call_llm(self, agent_id, prompt, **kwargs):
        import json as _json
        turn = self.turns.pop(0)
        if isinstance(turn, ChatResponse):
            return SimpleNamespace(text=turn.text)
        text = turn if isinstance(turn, str) else _json.dumps(turn)
        return SimpleNamespace(text=text)

    async def use_tool(self, agent_id, name, **kwargs):
        self.tool_calls.append((name, kwargs))
        return await self.executor.execute(
            name, agent_id=agent_id, caller_user_id=kwargs.get("user_id"), **{
                key: value for key, value in kwargs.items()
                if key not in {"user_id", "approval_id", "required_action"}
            }, approval_id=kwargs.get("approval_id"),
            required_action=kwargs.get("required_action"))

    def tool_preferred_action(self, name):
        return "write"

    def tool_policy_decision(self, name, action, arguments):
        if name == "workspace.write_file":
            return PolicyDecision(
                Decision.ask, "workspace writes require approval", "test/write")
        return PolicyDecision(Decision.allow, "allowed", "test/allow")

    def approval_proposal(self, name, action, arguments, *, user_id=None,
                          agent_id=None, organization_id=None,
                          workspace_root=None):
        return self.executor.approval_proposal(
            name, action, arguments, caller_user_id=user_id,
            agent_id=agent_id, workspace_root=workspace_root)[0]

    def find_run_grant(self, name, action, arguments, *, run_id=None,
                       user_id=None, agent_id=None, organization_id=None,
                       workspace_root=None, conversation_id=None,
                       project_id=None, workspace_id=None, delegated=False):
        proposal = self.approval_proposal(
            name, action, arguments, user_id=user_id, agent_id=agent_id,
            organization_id=organization_id, workspace_root=workspace_root)
        matches = grants.applicable_grants(
            principal_id=user_id, organization_id=organization_id,
            agent_scope=agent_id, capability=proposal.get("capability", ""),
            action=action or "execute", resource=proposal.get("exact", ""),
            environment=proposal.get("environment", ""),
            run_id=run_id, conversation_id=conversation_id,
            project_id=project_id, workspace_id=workspace_id,
            delegated=delegated,
        )
        return matches[0] if matches else None

    def find_run_approval(self, name, action, arguments, *, run_id=None,
                          user_id=None):
        return approvals.find_run_approved(
            user_id, run_id, name, action, arguments)

    def request_tool_approval(self, name, action, arguments, *, reason,
                              run_id=None, user_id=None, agent_id=None,
                              proposal=None, context=None):
        self.proactive_requests.append(
            (name, action, arguments, reason, proposal))
        return approvals.request_approval(
            name, action, arguments, user_id=self.user_id,
            agent_id=agent_id, run_id=run_id, reason=reason,
            proposal=proposal, context=context,
        )

    async def await_tool_approval(self, name, action, arguments, *, reason,
                                 run_id=None, user_id=None, agent_id=None,
                                 proposal=None, context=None, on_request=None):
        self.approval_waits += 1
        request = approvals.request_approval(
            name, action, arguments, user_id=self.user_id,
            agent_id=agent_id, run_id=run_id, reason=reason,
            proposal=proposal, context=context)
        if on_request:
            on_request(request)
        approvals.decide(request["id"], bool(self.approve), self.user_id)
        return SimpleNamespace(
            status="approved" if self.approve else "denied",
            approval_id=request["id"], reason=reason)


class LoopApprovalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old_path = database.DB_PATH
        old_url = database.DATABASE_URL
        database.DB_PATH = Path(self.tmp.name) / "loop.sqlite3"
        database.DATABASE_URL = ""
        self.addCleanup(setattr, database, "DB_PATH", old_path)
        self.addCleanup(setattr, database, "DATABASE_URL", old_url)
        database.init_db()
        auth.create_admin("loopuser", "looppass1")
        self.user_id = 1
        self.workspace = Path(self.tmp.name) / "workspace"
        self.workspace.mkdir()
        self.spec = {
            "name": "workspace.write_file",
            "description": "Write a file",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string"}, "content": {"type": "string"}}},
            "side_effects": "write",
            "actions": ["write"],
        }

    def runtime(self, turns, approve=True):
        registry = ToolRegistry([WriteFileTool()])
        executor = ToolExecutor(
            registry, approval_config={"enabled": True})
        return _ChatRuntime(turns, executor, self.user_id, approve)

    def native_loop(self, runtime):
        return NativeLoop(
            runtime, "agent-1", "Write files.",
            [self.spec], NativeLoopConfig(max_steps=3),
        )

    async def test_native_approval_executes_once_and_emits_events(self):
        runtime = self.runtime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="workspace__write_file",
                arguments={"path": "note.txt", "content": "hello"})]),
            ChatResponse(text="written"),
        ])
        events = []
        loop = self.native_loop(runtime)
        loop.on_event = events.append
        import vira.tools.core.context as tool_context
        token = tool_context.workspace.set(str(self.workspace))
        self.addCleanup(tool_context.workspace.reset, token)
        result = await loop.run("write note.txt", user_id=self.user_id,
                                workspace=str(self.workspace))
        self.assertEqual(result.text, "written")
        self.assertEqual((self.workspace / "note.txt").read_text(), "hello")
        self.assertEqual(runtime.tool_calls[0][1].get("approval_id") is not None, True)
        types = [event["type"] for event in events]
        self.assertIn("approval_required", types)
        self.assertIn("approval_resolved", types)

    async def test_native_loop_uses_a_run_folder_grant_without_reasking(self):
        grants.create_grant(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource_pattern="workspace:/**", environment="host_workspace",
            temporal_scope="run", scope_id="run-grant",
        )
        runtime = self.runtime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="workspace__write_file",
                arguments={"path": "note.txt", "content": "one"})]),
            ChatResponse(tool_calls=[ToolCall(
                id="c2", name="workspace__write_file",
                arguments={"path": "other.txt", "content": "two"})]),
            ChatResponse(text="written both"),
        ])
        loop = self.native_loop(runtime)
        import vira.tools.core.context as tool_context
        token = tool_context.workspace.set(str(self.workspace))
        self.addCleanup(tool_context.workspace.reset, token)
        result = await loop.run(
            "write two files", user_id=self.user_id, run_id="run-grant",
            workspace=str(self.workspace))
        self.assertEqual(result.text, "written both")
        self.assertEqual((self.workspace / "note.txt").read_text(), "one")
        self.assertEqual((self.workspace / "other.txt").read_text(), "two")
        self.assertEqual(runtime.approval_waits, 0)
        self.assertEqual(len(runtime.tool_calls), 2)
        self.assertTrue(runtime.tool_calls[0][1].get("grant_id"))
        self.assertTrue(runtime.tool_calls[1][1].get("grant_id"))

    async def test_native_loop_uses_a_conversation_grant_across_runs(self):
        grants.create_grant(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource_pattern="workspace:/**", environment="host_workspace",
            temporal_scope="conversation", scope_id="conv-1",
        )
        runtime = self.runtime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="workspace__write_file",
                arguments={"path": "a.txt", "content": "one"})]),
            ChatResponse(text="written"),
        ])
        loop = self.native_loop(runtime)
        import vira.tools.core.context as tool_context
        token = tool_context.workspace.set(str(self.workspace))
        self.addCleanup(tool_context.workspace.reset, token)
        result = await loop.run(
            "write a file", user_id=self.user_id, run_id="run-new",
            conversation_id="conv-1", workspace=str(self.workspace))
        self.assertEqual(result.text, "written")
        self.assertEqual((self.workspace / "a.txt").read_text(), "one")
        self.assertEqual(runtime.approval_waits, 0)
        self.assertTrue(runtime.tool_calls[0][1].get("grant_id"))

    async def test_delegated_call_requires_delegate_grant(self):
        grants.create_grant(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource_pattern="workspace:/**", environment="host_workspace",
            temporal_scope="run", scope_id="run-parent", delegate=True,
        )
        runtime = self.runtime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="workspace__write_file",
                arguments={"path": "child.txt", "content": "child"})]),
            ChatResponse(text="child wrote"),
        ])
        loop = self.native_loop(runtime)
        import vira.tools.core.context as tool_context
        token = tool_context.workspace.set(str(self.workspace))
        self.addCleanup(tool_context.workspace.reset, token)
        result = await loop.run(
            "write child file", user_id=self.user_id, run_id="run-parent",
            parent_run_id="run-root", delegation_chain=("chatbot", "coder"),
            workspace=str(self.workspace))
        self.assertEqual(result.text, "child wrote")
        self.assertEqual((self.workspace / "child.txt").read_text(), "child")
        self.assertEqual(runtime.approval_waits, 0)
        self.assertTrue(runtime.tool_calls[0][1].get("grant_id"))

    async def test_background_run_does_not_block_on_approval(self):
        runtime = self.runtime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="workspace__write_file",
                arguments={"path": "note.txt", "content": "hello"})]),
            ChatResponse(text="needs approval"),
        ])
        loop = self.native_loop(runtime)
        import vira.tools.core.context as tool_context
        token = tool_context.workspace.set(str(self.workspace))
        self.addCleanup(tool_context.workspace.reset, token)
        result = await loop.run(
            "write note.txt", user_id=self.user_id, run_id="run-bg",
            workspace=str(self.workspace), proactive=True)
        self.assertEqual(result.text, "needs approval")
        self.assertFalse((self.workspace / "note.txt").exists())
        self.assertEqual(runtime.approval_waits, 0)
        self.assertEqual(len(runtime.proactive_requests), 1)
        self.assertIn("APPROVAL_REQUIRED", result.steps[0].observation)

    async def test_native_approval_stores_permission_context(self):
        runtime = self.runtime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="workspace__write_file",
                arguments={"path": "note.txt", "content": "hello"})]),
            ChatResponse(text="written"),
        ])
        loop = self.native_loop(runtime)
        import vira.tools.core.context as tool_context
        token = tool_context.workspace.set(str(self.workspace))
        self.addCleanup(tool_context.workspace.reset, token)
        await loop.run(
            "write note.txt", user_id=self.user_id, run_id="run-context",
            conversation_id="conv-context", workspace=str(self.workspace))
        request = approvals.list_requests(self.user_id)[0]
        self.assertEqual(request["context"]["run_id"], "run-context")
        self.assertEqual(request["context"]["conversation_id"],
                         "conv-context")
        self.assertEqual(request["context"]["agent_id"], "agent-1")

    async def test_native_denial_does_not_write(self):
        runtime = self.runtime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="workspace__write_file",
                arguments={"path": "note.txt", "content": "hello"})]),
            ChatResponse(text="not written"),
        ], approve=False)
        loop = self.native_loop(runtime)
        import vira.tools.core.context as tool_context
        token = tool_context.workspace.set(str(self.workspace))
        self.addCleanup(tool_context.workspace.reset, token)
        result = await loop.run("write note.txt", user_id=self.user_id,
                                workspace=str(self.workspace))
        self.assertEqual(result.text, "not written")
        self.assertFalse((self.workspace / "note.txt").exists())
        self.assertIn("approval denied", result.steps[0].observation.lower())

class RuntimeApprovalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old_path = database.DB_PATH
        old_url = database.DATABASE_URL
        database.DB_PATH = Path(self.tmp.name) / "runtime.sqlite3"
        database.DATABASE_URL = ""
        self.addCleanup(setattr, database, "DB_PATH", old_path)
        self.addCleanup(setattr, database, "DATABASE_URL", old_url)
        database.init_db()
        auth.create_admin("runtimeuser", "runtimepass1")
        self.user_id = 1

    def runtime(self, wait_seconds=2, poll_seconds=0.02):
        executor = SimpleNamespace(
            _approval_config={
                "enabled": True, "wait_seconds": wait_seconds,
                "poll_seconds": poll_seconds, "ttl_minutes": 5,
            })
        return AgentRuntime(
            memory_manager=None, llm_manager=None, tool_executor=executor,
            context_manager=None,
        )

    async def test_wait_approves_and_returns_the_request(self):
        runtime = self.runtime()
        seen = []

        async def decide_later():
            await asyncio.sleep(0.05)
            pending = approvals.list_requests(self.user_id, "pending")
            approvals.decide(pending[0]["id"], True, self.user_id)

        task = asyncio.create_task(decide_later())
        outcome = await runtime.await_tool_approval(
            "workspace.write_file", "write", {"path": "a"},
            reason="agent rule", user_id=self.user_id, on_request=seen.append,
        )
        await task
        self.assertEqual(outcome.status, "approved")
        self.assertEqual(seen[0]["status"], "pending")

    async def test_wait_denies_and_times_out(self):
        runtime = self.runtime(wait_seconds=0.2, poll_seconds=0.02)
        denied = await asyncio.wait_for(runtime.await_tool_approval(
            "workspace.write_file", "write", {"path": "deny"},
            reason="agent rule", user_id=self.user_id,
        ), timeout=1)
        # Nothing decided it, so the bounded wait expires.
        self.assertEqual(denied.status, "expired")

        async def decide_no():
            await asyncio.sleep(0.03)
            pending = approvals.list_requests(self.user_id, "pending")
            approvals.decide(pending[0]["id"], False, self.user_id)

        task = asyncio.create_task(decide_no())
        outcome = await runtime.await_tool_approval(
            "workspace.write_file", "write", {"path": "no"},
            reason="agent rule", user_id=self.user_id,
        )
        await task
        self.assertEqual(outcome.status, "denied")


if __name__ == "__main__":
    unittest.main()
