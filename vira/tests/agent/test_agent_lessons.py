"""Agent lessons are procedural knowledge scoped by user and stable role."""
import tempfile
import unittest
from pathlib import Path

from vira.agent.lessons import LessonStore
from vira.agent.loop_result import LoopResult, Step
from vira.identity.auth import auth, database
from vira.knowledge import service


class _Runtime:
    async def knowledge_search(self, agent_id, query, **kwargs):
        return await service.search(query, **kwargs)

    async def knowledge_write(self, agent_id, content, **kwargs):
        return await service.write(content, **kwargs)


class _Agent:
    def __init__(self, role="researcher"):
        self.agent_id = "runtime-uuid-1"
        self.name = "Researcher"
        self.role = role
        self.runtime = _Runtime()


class LessonKnowledgeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "lessons.sqlite3"
        database.init_db()
        auth.create_admin("one", "password1")
        database.create_user("two", auth.hash_password("password2"),
                             "recovery", role="user")

    def tearDown(self):
        self.tmp.cleanup()

    def result(self):
        return LoopResult(
            text="done",
            steps=[
                Step("tool", "web.search", {"query": "bad"},
                     "ERROR: empty query", ok=False),
                Step("tool", "web.search", {"query": "good"},
                     "result", ok=True),
            ],
        )

    async def test_lesson_is_agent_scope_procedure_and_user_private(self):
        store = LessonStore(_Agent("researcher"))
        self.assertEqual(await store.learn(1, "c1", "search", self.result()), 1)
        remembered = await store.recall(1, "web search")
        self.assertEqual(len(remembered), 1)
        self.assertIn("it worked with", remembered[0])
        self.assertEqual(await store.recall(2, "web search"), [])

        items = await service.list_items(
            user_id=1, agent_role="researcher", scopes=["agent"])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["kind"], "procedure")
        self.assertEqual(items[0]["scope"], "agent")
        self.assertEqual(items[0]["scope_id"], "researcher")

    async def test_duplicate_lesson_does_not_cross_users(self):
        first = LessonStore(_Agent())
        second = LessonStore(_Agent())
        await first.learn(1, "c1", "search", self.result())
        await second.learn(2, "c2", "search", self.result())
        mine = await service.list_items(
            user_id=1, agent_role="researcher", scopes=["agent"])
        theirs = await service.list_items(
            user_id=2, agent_role="researcher", scopes=["agent"])
        self.assertEqual(len(mine), 1)
        self.assertEqual(len(theirs), 1)
        self.assertNotEqual(mine[0]["id"], theirs[0]["id"])


if __name__ == "__main__":
    unittest.main()
