"""Layer 3: background subagent runs and the subagent tool."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from vira.agent.builtin.chat_agent import ChatAgent
from vira.agent.base_agent import TaskRequest
from vira.agent.subagents import SubagentLimits, SubagentManager
from vira.agent.runtime import run_store
from vira.identity.auth import auth, database
from vira.integrations.llm.contracts import ChatResponse
from vira.tests.support import tool_actions, tool_spec
from vira.tools import ToolPermission, text_result
from vira.tools.core.registry import ToolRegistry
from vira.tools.packs.workspace.tools import ReadFileTool


class _Tool:
    def __init__(self, name, actions=("read",)):
        self.name = name
        self.description = f"{name} tool"
        self.permissions = ToolPermission(actions=list(actions))
        self.server_name = None
        self.side_effects = SimpleNamespace(value="read")
        self.tags = ()
        self.aliases = ()

    def get_schema(self):
        return {"type": "object", "properties": {"path": {"type": "string"}}}


class _Registry:
    version = 1

    def __init__(self, tools):
        self._tools = {tool.name: tool for tool in tools}

    def get(self, name):
        return self._tools.get(name)


class _Executor:
    def __init__(self, tools):
        self._registry = _Registry(tools)
        self._approval_config = {"enabled": True}

    @property
    def version(self):
        return self._registry.version

    def list_tools(self):
        return list(self._registry._tools)

    def tool_actions(self, name):
        tool = self._registry.get(name)
        return tool_actions(tool) if tool is not None else []

    def tool_spec(self, name):
        tool = self._registry.get(name)
        return tool_spec(name, tool) if tool is not None else None


class _Runtime:
    def __init__(self, replies=None, tools=None):
        self.replies = list(replies or [])
        self.tool_executor = _Executor(tools or [_Tool("vira.rag_search")])
        self.messages = []
        self.tool_calls = []

    async def get_context(self, agent_id):
        return SimpleNamespace(agent_id=agent_id)

    async def chat_llm(self, **kwargs):
        return ChatResponse(text=self.replies.pop(0) if self.replies else "done")

    async def call_llm(self, agent_id, prompt, **kwargs):
        return SimpleNamespace(text=self.replies.pop(0) if self.replies else "done")

    async def use_tool(self, agent_id, tool_name, **kwargs):
        self.tool_calls.append((tool_name, kwargs))
        return text_result("ok")

    async def memory_operation(self, agent_id, operation, **kwargs):
        return [] if operation != "store" else "id"

    async def send_agent_message(self, *args, **kwargs):
        self.messages.append((args, kwargs))


class SubagentDBTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old_path = database.DB_PATH
        old_url = database.DATABASE_URL
        database.DB_PATH = Path(self.tmp.name) / "subagents.sqlite3"
        database.DATABASE_URL = ""
        self.addCleanup(setattr, database, "DB_PATH", old_path)
        self.addCleanup(setattr, database, "DATABASE_URL", old_url)
        database.init_db()
        auth.create_admin("subuser", "subpass1")
        self.user_id = 1
        self.conversation = database.create_conversation(self.user_id, "Subagents")
        message = database.append_message(
            self.conversation, self.user_id, "user", "research")
        self.parent_run = database.create_run(
            self.conversation, self.user_id, message["id"], "chat", "corr")
        self.manager = SubagentManager()

    async def _start(self, runner, *, depth=1, limits=None, task="work"):
        return await self.manager.start(
            runner=runner, definition="researcher", task=task,
            user_id=self.user_id, conversation_id=self.conversation,
            parent_run_id=self.parent_run, depth=depth,
            limits=limits or SubagentLimits(),
        )

    async def test_migration_adds_subagent_columns(self):
        with database.get_connection() as conn:
            for table in ("agent_runs", "incognito_runs"):
                columns = {row["name"] for row in conn.execute(
                    f"PRAGMA table_info({table})")}
                for column in ("parent_run_id", "kind", "definition", "depth",
                               "result_text"):
                    self.assertIn(column, columns, f"{table}.{column}")

    async def test_background_run_completes_and_reports_to_parent(self):
        async def runner(run_id):
            await asyncio.sleep(0.05)
            return f"report from {run_id}"

        started = await self._start(runner)
        self.assertEqual(started["status"], "queued")
        self.assertTrue(self.manager.active(started["run_id"]))
        status = await self.manager.wait(
            started["run_id"], self.user_id, timeout=2)
        self.assertEqual(status["status"], "succeeded")
        self.assertIn("report from", status["result"])
        self.assertFalse(self.manager.active(started["run_id"]))

        events = [event["event_type"] for event in
                  run_store.list_events(self.parent_run)]
        self.assertIn("subagent_started", events)
        self.assertIn("subagent_finished", events)
        self.assertEqual(events.count("subagent_started"), 1)
        self.assertEqual(events.count("subagent_finished"), 1)

    async def test_depth_and_concurrency_limits(self):
        with self.assertRaises(ValueError):
            await self._start(lambda run_id: asyncio.sleep(0), depth=2)

        gate = asyncio.Event()

        async def blocked(run_id):
            await gate.wait()
            return "done"

        first = await self._start(blocked, limits=SubagentLimits(max_concurrent=1))
        with self.assertRaises(ValueError):
            await self._start(blocked, limits=SubagentLimits(max_concurrent=1))
        self.manager.cancel(first["run_id"], self.user_id)
        gate.set()
        await asyncio.sleep(0.02)

    async def test_cancel_marks_the_child_cancelled(self):
        async def slow(run_id):
            await asyncio.sleep(10)
            return "late"

        started = await self._start(slow)
        await asyncio.sleep(0.02)
        self.assertTrue(self.manager.cancel(started["run_id"], self.user_id))
        await asyncio.sleep(0.05)
        status = self.manager.status(started["run_id"], self.user_id)
        self.assertEqual(status["status"], "cancelled")

    async def test_other_users_cannot_read_or_cancel_a_child(self):
        async def runner(run_id):
            return "secret"

        started = await self._start(runner)
        await self.manager.wait(started["run_id"], self.user_id, timeout=2)
        self.assertIsNone(self.manager.status(started["run_id"], 99))
        self.assertFalse(self.manager.cancel(started["run_id"], 99))
        self.assertEqual(
            self.manager.status(started["run_id"], self.user_id)["result"], "secret")

    async def test_restart_marks_children_interrupted(self):
        run_id = database.create_subagent_run(
            self.parent_run, self.conversation, self.user_id, "researcher",
            "corr", "researcher", 1)
        database.mark_interrupted_runs()
        run = database.get_run(run_id, self.user_id)
        self.assertEqual(run["status"], "failed")
        self.assertIn("restart", run["error"])

    async def test_tool_starts_and_waits_for_the_child(self):
        definitions = Path(self.tmp.name) / "definitions"
        definitions.mkdir()
        (definitions / "researcher.md").write_text(
            "---\nname: researcher\ndescription: Finds facts.\n"
            "tools: []\nmax_steps: 2\n---\nReturn a short report.\n",
            encoding="utf-8")
        runtime = _Runtime(["child report"])
        agent = ChatAgent(runtime, {
            "delegation": True,
            "background_subagents": True,
            "definitions_dir": str(definitions),
            "learn_lessons": False,
            "max_steps": 2,
        })
        request = TaskRequest(
            input={"message": "research this"},
            user_id=self.user_id,
            conversation_id=self.conversation,
            run_id=self.parent_run,
        )
        tool = agent._make_subagent_tool(request)
        started = json.loads(await tool(
            {"action": "start", "agent": "researcher", "task": "find facts"}))
        self.assertEqual(started["status"], "queued")
        result = json.loads(await tool(
            {"action": "wait", "run_id": started["run_id"], "timeout": 3}))
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["result"].strip(), "child report")

    async def test_start_rejects_unknown_agent(self):
        runtime = _Runtime([])
        agent = ChatAgent(runtime, {
            "delegation": True, "background_subagents": True,
            "learn_lessons": False,
        })
        request = TaskRequest(
            input={"message": "x"}, user_id=self.user_id,
            conversation_id=self.conversation, run_id=self.parent_run)
        tool = agent._make_subagent_tool(request)
        result = await tool({"action": "start", "agent": "missing", "task": "x"})
        self.assertTrue(result.startswith("ERROR: unknown agent"))


if __name__ == "__main__":
    unittest.main()
