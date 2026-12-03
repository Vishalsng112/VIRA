"""Admin profile catalog and markdown profile management."""
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vira.api.routes.agent_versions import build_agent_version_router
from vira.identity.auth import auth, database
from vira.identity.ports import UserPrincipal


class _Config:
    def __init__(self, profiles_dir):
        self.profiles_dir = profiles_dir

    def get(self, key, default=None):
        if key == "agent_policy.profiles_dir":
            return self.profiles_dir
        return default


class _Kernel:
    def __init__(self, profiles_dir):
        self.config_manager = _Config(profiles_dir)
        self.agent_service = None


class AgentProfileApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "profiles.sqlite3"
        database.init_db()
        auth.create_admin("root", "rootpass1")
        self.user_id = database.get_user_by_username("root")["id"]
        self.kernel = _Kernel(str(Path(self.tmp.name) / "profiles"))
        principal = UserPrincipal(
            user_id=self.user_id, username="root", roles=("admin",),
            session_id="session")
        app = FastAPI()
        app.include_router(build_agent_version_router(
            self.kernel, lambda: principal))
        self.client = TestClient(app)

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_catalog_update_and_delete_profile(self):
        payload = {
            "name": "team/reviewer",
            "description": "Reviews team changes.",
            "mode": "subagent",
            "policy": "chat",
            "max_steps": 4,
            "expose": ["workspace.read_file"],
            "prompt": "Review the supplied change and report concrete issues.",
        }
        created = self.client.post("/api/v1/agents/profiles", json=payload)
        self.assertEqual(created.status_code, 200, created.text)
        self.assertTrue(created.json()["applied"] is False)

        catalog = self.client.get("/api/v1/agents/catalog")
        self.assertEqual(catalog.status_code, 200, catalog.text)
        items = {item["name"]: item for item in catalog.json()["items"]}
        self.assertIn("team/reviewer", items)
        self.assertTrue(items["team/reviewer"]["editable"])
        self.assertEqual(items["team/reviewer"]["mode"], "subagent")
        self.assertIn("researcher", items)
        self.assertFalse(items["researcher"]["editable"])

        payload["prompt"] = "Updated review instructions."
        updated = self.client.post("/api/v1/agents/profiles", json=payload)
        self.assertEqual(updated.status_code, 200, updated.text)
        body = (Path(self.kernel.config_manager.profiles_dir)
                / "team" / "reviewer.md").read_text(encoding="utf-8")
        self.assertIn("Updated review instructions.", body)

        deleted = self.client.delete("/api/v1/agents/profiles/team/reviewer")
        self.assertEqual(deleted.status_code, 204, deleted.text)
        self.assertFalse((Path(self.kernel.config_manager.profiles_dir)
                          / "team" / "reviewer.md").exists())

    def test_invalid_profile_name_is_rejected(self):
        response = self.client.post("/api/v1/agents/profiles", json={
            "name": "../escape", "description": "bad", "prompt": "bad"})
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
