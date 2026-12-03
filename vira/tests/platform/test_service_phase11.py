"""Phase 11: knowledge, memory and insights service components."""
import tempfile
import unittest
from pathlib import Path

from vira.identity.auth import auth, database
from vira.devices.insights.component import InsightsService
from vira.platform.kernel.supervisor import ComponentSupervisor
from vira.knowledge.component import KnowledgeService
from vira.knowledge.memory.component import MemoryService


class ContextServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_path = database.DB_PATH
        database.DB_PATH = Path(self.temp.name) / "services.sqlite3"
        database.init_db()
        auth.create_admin("root", "rootpass1")

    async def asyncTearDown(self):
        database.DB_PATH = self.old_path
        self.temp.cleanup()

    async def test_services_start_and_expose_ports(self):
        supervisor = ComponentSupervisor()
        knowledge = KnowledgeService({"backend": "sql", "cache": "none"})
        memory = MemoryService()
        insights = InsightsService()
        for component in (knowledge, memory, insights):
            supervisor.register(component)
        await supervisor.start_all()

        self.assertIs(supervisor.capabilities.require(
            "knowledge.read", version=1), knowledge)
        self.assertIs(supervisor.capabilities.require(
            "knowledge.persist", version=1), knowledge)
        self.assertIs(supervisor.capabilities.require("memory"), memory)
        self.assertIs(supervisor.capabilities.require("insights"), insights)

        written = await supervisor.capabilities.require("knowledge.persist").write(
            "The user prefers ISO dates.",
            user_id=1, requested_by_user=True)
        self.assertEqual(written["scope"], "personal")
        found = await supervisor.capabilities.require("knowledge.read").search(
            "ISO dates", user_id=1)
        self.assertTrue(found)
        self.assertEqual(found[0]["id"], written["id"])

        corrected = await supervisor.capabilities.require("knowledge.persist").correct(
            written["id"], "The user prefers ISO-8601 dates.",
            user_id=1)
        self.assertEqual(corrected["supersedes"], written["id"])
        self.assertTrue(knowledge.revisions(written["id"]))

        memory_id = await supervisor.capabilities.require("memory").store(
            "Prefers concise answers", user_id=1)
        self.assertTrue(memory_id)
        memories = await supervisor.capabilities.require("memory").retrieve(
            "concise", user_id=1)
        self.assertTrue(memories)
        self.assertTrue(await supervisor.capabilities.require("memory").delete(
            memory_id, user_id=1))

        fleet = supervisor.capabilities.require("insights").build_fleet()
        self.assertIn("devices", fleet)
        self.assertEqual(
            supervisor.capabilities.require("insights").list_daily("missing"), [])

        await supervisor.stop_all()
        self.assertFalse(supervisor.capabilities.has("knowledge.read"))
        self.assertFalse(supervisor.capabilities.has("memory"))
        self.assertFalse(supervisor.capabilities.has("insights"))


if __name__ == "__main__":
    unittest.main()
