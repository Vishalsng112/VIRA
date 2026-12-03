"""Level 5: policy explain, effective-policy API and config migration."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vira.api.routes_policy import build_policy_router
from vira.migrate_config import migrate
from vira.security.policy.cli import explain_request


class ExplainTests(unittest.TestCase):
    def test_explain_host_write(self):
        text = explain_request(
            agent="chatbot", tool="workspace.write_file", action="write",
            path="src/app.py", role="admin")
        self.assertIn("Decision: ask", text)
        self.assertIn("chat/host-workspace-write", text)
        self.assertIn("workspace:/src/app.py", text)

    def test_explain_host_command_asks(self):
        text = explain_request(
            agent="chatbot", tool="shell.run", action="execute",
            command="date", role="admin")
        self.assertIn("Decision: ask", text)


class EffectivePolicyTests(unittest.TestCase):
    def test_endpoint_returns_the_agent_policy(self):
        class Registry:
            async def get_instance(self, agent_id):
                return SimpleNamespace(policy_name="chat")

            async def get_metadata(self, agent_id):
                return SimpleNamespace(agent_id=agent_id)

        class Config:
            @staticmethod
            def get(key, default=None):
                if key == "security.policy":
                    return {
                        "default": "deny",
                        "policies": {"chat": {
                            "grants": ["filesystem.read"],
                            "scope": ["workspace:/**"],
                            "rules": [{"id": "read", "match": {
                                "capability": "filesystem.read"},
                                "effect": "allow"}],
                        }},
                    }
                return default

        class Kernel:
            agent_service = SimpleNamespace(registry=Registry())
            config_manager = Config()

        app = FastAPI()
        app.include_router(build_policy_router(
            Kernel(), lambda: SimpleNamespace(user_id=1)))
        response = TestClient(app).get("/api/v1/agents/chatbot/policy")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["policy"], "chat")
        self.assertEqual(payload["default"], "deny")
        self.assertIn("filesystem.read", payload["grants"])
        self.assertEqual(payload["rules"][0]["id"], "read")


class MigrationTests(unittest.TestCase):
    def test_old_approval_config_becomes_policy(self):
        old = {
            "security": {
                "approvals": {
                    "enabled": True,
                    "safe_tools": ["workspace.sandbox"],
                    "destructive_tools": ["runtime.run"],
                    "unknown_tools": False,
                }
            },
        }
        migrated, changes = migrate(old)
        policy = migrated["security"]["policy"]
        self.assertEqual(policy["default"], "allow")
        ids = [rule["id"] for rule in policy["policies"]["chat"]["rules"]]
        self.assertIn("allow-all", ids)
        self.assertTrue(any(rule_id.startswith("migrated-destructive")
                            for rule_id in ids))
        for key in ("safe_tools", "destructive_tools", "unknown_tools"):
            self.assertNotIn(key, migrated["security"]["approvals"])
        self.assertTrue(changes)

    def test_already_migrated_config_is_unchanged(self):
        current = {"security": {"policy": {"default": "deny"},
                                "approvals": {"enabled": True}}}
        migrated, changes = migrate(current)
        self.assertEqual(changes, [])
        self.assertEqual(migrated, current)

    def test_migration_is_idempotent(self):
        old = {"security": {"approvals": {"safe_tools": ["workspace.sandbox"]}}}
        first, _ = migrate(old)
        second, changes = migrate(first)
        self.assertEqual(changes, [])
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
