"""The deterministic curator agent runs consolidation on demand."""
import tempfile
import unittest
from pathlib import Path

from vira.agent.builtin.curator_agent import CuratorAgent
from vira.agent.base_agent import TaskRequest
from vira.identity.auth import auth, database
from vira.knowledge import service


class CuratorAgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "curator.sqlite3"
        database.init_db()
        auth.create_admin("root", "rootpass1")
        self.user_id = database.get_user_by_username("root")["id"]

    def tearDown(self):
        self.tmp.cleanup()

    async def test_curator_promotes_eligible_knowledge(self):
        item = await service.write(
            "The staging database is in us-east-1.",
            user_id=self.user_id, agent_role="ops", confidence=0.99,
            metadata={"confirmations": 4})
        agent = CuratorAgent()
        result = await agent.run_task(TaskRequest(input="global"))
        self.assertIn("promoted=1", result.text)
        self.assertEqual(result.data["consolidation"]["promoted"], 1)
        self.assertEqual(service.get_store().get(item["id"])["scope"], "agent")
        globals_ = service.get_store().list_items(scope="global", limit=10)
        self.assertTrue(any("us-east-1" in row["content"] for row in globals_))


if __name__ == "__main__":
    unittest.main()
