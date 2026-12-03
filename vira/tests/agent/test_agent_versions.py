"""Versioned agent definitions and prompt rollback."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vira.agent import versioning
from vira.api.routes.agent_versions import build_agent_version_router
from vira.identity.auth import database


def _definition(**overrides):
    payload = {
        "agent_id": "chatbot",
        "name": "Chatbot",
        "version": "1.0.0",
        "module": "vira.agent.builtin.chat_agent",
        "class_name": "ChatAgent",
        "description": "Default chat agent",
        "capabilities": [],
        "subscribed_events": ["user.message"],
        "config": {"system_prompt": "first prompt", "temperature": 0.1},
        "enabled": True,
    }
    payload.update(overrides)
    return payload


class VersionStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "versions.sqlite3"
        database.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_unchanged_definition_does_not_duplicate_revision(self):
        first = versioning.save_definition(_definition())
        again = versioning.save_definition(_definition())
        self.assertEqual(first["revision"], 1)
        self.assertEqual(again["revision"], 1)
        self.assertEqual(len(versioning.list_versions("chatbot")), 1)

    def test_prompt_versions_table_is_a_versioned_migration(self):
        with database.get_connection() as conn:
            row = conn.execute(
                "SELECT name FROM schema_migrations WHERE version = 24"
            ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["name"], "prompt_versions")

    def test_edit_creates_revision_and_activation_restores_payload(self):
        versioning.save_definition(_definition())
        second = versioning.save_definition(_definition(
            version="1.0.1",
            config={"system_prompt": "second prompt", "temperature": 0.2},
        ))
        self.assertEqual(second["revision"], 2)
        self.assertEqual(
            database.get_agent_definition("chatbot")["config"]["system_prompt"],
            "second prompt")

        restored = versioning.activate_version("chatbot", 1)
        self.assertEqual(restored["revision"], 1)
        live = database.get_agent_definition("chatbot")
        self.assertEqual(live["version"], "1.0.0")
        self.assertEqual(live["config"]["system_prompt"], "first prompt")
        self.assertEqual(len(versioning.list_versions("chatbot")), 2)

    def test_versions_are_scoped_per_agent(self):
        versioning.save_definition(_definition())
        versioning.save_definition(_definition(
            agent_id="other-agent", name="Other Agent"))
        self.assertEqual(len(versioning.list_versions("chatbot")), 1)
        self.assertEqual(len(versioning.list_versions("other-agent")), 1)

    def test_missing_revision_raises(self):
        with self.assertRaises(versioning.DefinitionNotFound):
            versioning.get_version("chatbot", 99)
        with self.assertRaises(versioning.DefinitionNotFound):
            versioning.activate_version("chatbot", 99)


class AgentVersionApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "versions-api.sqlite3"
        database.init_db()
        admin = SimpleNamespace(user_id=1, username="root",
                                roles=("admin",), is_admin=True)
        app = FastAPI()
        app.include_router(build_agent_version_router(
            SimpleNamespace(agent_service=None), lambda: admin))
        self.client = TestClient(app)

    def tearDown(self):
        self.tmp.cleanup()

    def _body(self, prompt="first prompt", version="1.0.0"):
        return {
            "name": "Chatbot",
            "version": version,
            "module": "vira.agent.builtin.chat_agent",
            "class_name": "ChatAgent",
            "description": "Default chat agent",
            "subscribed_events": ["user.message"],
            "config": {"system_prompt": prompt, "temperature": 0.1},
            "enabled": True,
        }

    def test_save_list_get_and_activate(self):
        saved = self.client.put("/api/v1/agents/chatbot",
                                json=self._body())
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["version"]["revision"], 1)
        self.assertFalse(saved.json()["applied"])

        second = self.client.put("/api/v1/agents/chatbot",
                                 json=self._body("second prompt", "1.0.1"))
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["version"]["revision"], 2)

        definition = self.client.get("/api/v1/agents/chatbot")
        self.assertEqual(definition.status_code, 200)
        self.assertEqual(
            definition.json()["agent"]["config"]["system_prompt"],
            "second prompt")

        listed = self.client.get("/api/v1/agents/chatbot/versions")
        self.assertEqual(listed.status_code, 200)
        revisions = [item["revision"] for item in listed.json()["versions"]]
        self.assertEqual(revisions, [2, 1])
        self.assertNotIn("payload", listed.json()["versions"][0])

        detail = self.client.get("/api/v1/agents/chatbot/versions/1")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(
            detail.json()["version"]["payload"]["config"]["system_prompt"],
            "first prompt")

        activated = self.client.post(
            "/api/v1/agents/chatbot/versions/1/activate")
        self.assertEqual(activated.status_code, 200)
        self.assertTrue(activated.json()["activated"])
        live = database.get_agent_definition("chatbot")
        self.assertEqual(live["config"]["system_prompt"], "first prompt")

    def test_missing_version_returns_404(self):
        self.client.put("/api/v1/agents/chatbot", json=self._body())
        self.assertEqual(
            self.client.get("/api/v1/agents/chatbot/versions/99").status_code,
            404)
        self.assertEqual(
            self.client.post(
                "/api/v1/agents/chatbot/versions/99/activate").status_code,
            404)

    def test_validation_rejects_missing_fields(self):
        response = self.client.put("/api/v1/agents/chatbot",
                                   json={"name": "Chatbot"})
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
