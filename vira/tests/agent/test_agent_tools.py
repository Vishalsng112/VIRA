"""Layer 5: todo, skill and question tools."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from vira.tests.support import tool_actions, tool_spec

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vira.agent.questions import make_question_tool, question_spec
from vira.agent.skills import discover_skills, make_skill_tool, skill_spec
from vira.agent.todos import make_todo_tool, todo_spec
from vira.agent.runtime import run_store
from vira.api.routes.questions import build_question_router
from vira.identity.auth import auth, database
from vira.tools.core import context as tool_context


def _skill(name, description, body):
    return (f"---\nname: {name}\ndescription: {description}\n---\n{body}\n")


class AgentToolDBTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old_path = database.DB_PATH
        old_url = database.DATABASE_URL
        database.DB_PATH = Path(self.tmp.name) / "agent-tools.sqlite3"
        database.DATABASE_URL = ""
        self.addCleanup(setattr, database, "DB_PATH", old_path)
        self.addCleanup(setattr, database, "DATABASE_URL", old_url)
        database.init_db()
        auth.create_admin("tooluser", "toolpass1")
        database.create_user("otheruser", auth.hash_password("otherpass1"), "recovery", role="user")
        self.user_id = 1
        self.other_user = 2
        self.conversation = database.create_conversation(self.user_id, "Tools")
        message = database.append_message(
            self.conversation, self.user_id, "user", "work")
        self.run_id = database.create_run(
            self.conversation, self.user_id, message["id"], "chat", "corr")

    def context(self):
        run_token = tool_context.run_id.set(self.run_id)
        user_token = tool_context.caller_user_id.set(self.user_id)
        self.addCleanup(tool_context.run_id.reset, run_token)
        self.addCleanup(tool_context.caller_user_id.reset, user_token)

    async def test_migration_creates_todo_and_question_tables(self):
        with database.get_connection() as conn:
            tables = {row["name"] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertIn("agent_run_todos", tables)
        self.assertIn("agent_questions", tables)

    async def test_todo_replace_read_cap_and_scoping(self):
        self.context()
        tool = make_todo_tool()
        written = json.loads(await tool({
            "action": "write",
            "items": [
                {"content": "read files", "status": "done"},
                {"content": "change code", "status": "in_progress"},
            ],
        }))
        self.assertEqual([item["content"] for item in written["items"]],
                         ["read files", "change code"])
        self.assertEqual(written["items"][1]["status"], "in_progress")

        read = json.loads(await tool({"action": "read"}))
        self.assertEqual(len(read["items"]), 2)
        self.assertEqual(database.list_run_todos(self.run_id, 99), [])

        capped = await tool({"action": "write", "items": [
            {"content": f"item {index}"} for index in range(30)]})
        self.assertEqual(len(json.loads(capped)["items"]), 20)
        events = [event["event_type"] for event in
                  run_store.list_events(self.run_id)]
        self.assertIn("todo", events)
        self.assertEqual(todo_spec()["name"], "todo")

    async def test_question_answers_and_times_out(self):
        self.context()
        tool = make_question_tool(default_timeout=2, poll_seconds=0.02)
        task = asyncio.create_task(tool({
            "header": "Choose", "prompt": "Which option?",
            "options": ["alpha", {"label": "beta", "description": "second"}],
        }))
        await asyncio.sleep(0.05)
        pending = database.list_questions(self.run_id, self.user_id, "pending")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["options"][1]["label"], "beta")
        database.answer_question(pending[0]["id"], self.user_id, "beta")
        result = json.loads(await task)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["answer"], "beta")

        from vira.agent.questions import make_question_tool as make_tool
        timed = make_tool(default_timeout=0.15, poll_seconds=0.02)
        answer = await timed({"prompt": "Nobody will answer"})
        self.assertTrue(answer.startswith("ERROR:"))

    async def test_question_api_enforces_run_ownership(self):
        question = database.create_question(
            self.run_id, self.user_id, "Pick", "Which?", ["a", "b"], False, 60)
        app = FastAPI()

        def user_dep():
            return SimpleNamespace(user_id=self.user_id, is_admin=False)

        app.include_router(build_question_router(user_dep))
        client = TestClient(app)
        response = client.post(
            f"/api/v1/runs/{self.run_id}/questions/{question['id']}",
            json={"answer": "a"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["question"]["status"], "answered")

        other = database.create_question(
            self.run_id, self.other_user, "Pick", "Which?", ["a"], False, 60)
        denied = client.post(
            f"/api/v1/runs/{self.run_id}/questions/{other['id']}",
            json={"answer": "a"})
        self.assertEqual(denied.status_code, 404)


class SkillTests(unittest.IsolatedAsyncioTestCase):
    def test_discovery_precedence_and_validation(self):
        first = Path(tempfile.mkdtemp())
        second = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: None)
        (first / "deploy.md").write_text(
            _skill("deploy", "First description", "first body"), encoding="utf-8")
        (second / "deploy.md").write_text(
            _skill("deploy", "Second description", "second body"), encoding="utf-8")
        (second / "bad.md").write_text(
            "---\nname: ../../escape\ndescription: bad\n---\nbody", encoding="utf-8")
        skills = discover_skills([str(first), str(second)])
        self.assertEqual(skills["deploy"].description, "Second description")
        self.assertIn("second body", skills["deploy"].body)
        self.assertNotIn("../../escape", skills)

    async def test_skill_tool_returns_instructions_and_rejects_unknown(self):
        directory = Path(tempfile.mkdtemp())
        (directory / "release.md").write_text(
            _skill("release", "Release steps", "1. run tests\n2. tag"),
            encoding="utf-8")
        skills = discover_skills([str(directory)])
        tool = make_skill_tool(skills)
        payload = json.loads(await tool({"name": "release"}))
        self.assertIn("run tests", payload["instructions"])
        self.assertTrue(skill_spec(skills)[0]["description"].startswith("Load"))
        self.assertTrue((await tool({"name": "missing"})).startswith("ERROR:"))


class FrameworkSpecTests(unittest.IsolatedAsyncioTestCase):
    def test_agent_exposes_the_three_tools(self):
        from vira.agent.builtin.chat_agent import ChatAgent
        from vira.agent.base_agent import TaskRequest

        class Tool:
            def __init__(self):
                self.name = "vira.rag_search"
                self.description = "search"
                self.permissions = SimpleNamespace(actions=["read"])
                self.server_name = None
                self.side_effects = SimpleNamespace(value="read")
                self.tags = ()
                self.aliases = ()

            def get_schema(self):
                return {"type": "object", "properties": {}}

        class Registry:
            version = 1

            def __init__(self):
                self._tools = {"vira.rag_search": Tool()}

            def get(self, name):
                return self._tools.get(name)

        class Executor:
            _approval_config = {"enabled": True}

            def __init__(self):
                self._registry = Registry()

            @property
            def version(self):
                return self._registry.version

            def list_tools(self):
                return ["vira.rag_search"]

            def tool_actions(self, name):
                tool = self._registry.get(name)
                return tool_actions(tool) if tool is not None else []

            def tool_spec(self, name):
                tool = self._registry.get(name)
                return tool_spec(name, tool) if tool is not None else None

        class Runtime:
            tool_executor = Executor()

            async def get_context(self, agent_id):
                return SimpleNamespace(agent_id=agent_id)

            async def chat_llm(self, **kwargs):
                raise RuntimeError("not used")

            async def use_tool(self, *args, **kwargs):
                raise RuntimeError("not used")

            async def memory_operation(self, *args, **kwargs):
                return []

        agent = ChatAgent(Runtime(), {
            "delegation": False, "background_subagents": False,
            "learn_lessons": False,
        })
        request = TaskRequest(input={"message": "x"}, user_id=1)
        extra_tools, specs = agent._framework_tools(request)
        names = {spec["name"] for spec in specs}
        self.assertIn("todo", names)
        self.assertIn("question", names)
        self.assertIn("todo", extra_tools)
        self.assertIn("question", extra_tools)


if __name__ == "__main__":
    unittest.main()
