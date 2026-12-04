"""Conversation, system, web console, CLI and route parity tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.cli import commands
from vira_server.platform.settings import ServerSettings


class ApiWebCliParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = ServerSettings(
            data_dir=self.root / "data",
            workspace_root=self.root / "workspaces",
            storage_root=self.root / "storage",
        )
        self.app = create_app(self.settings)
        self.client_context = TestClient(self.app)
        self.client = self.client_context.__enter__()
        self.client.post("/api/v1/auth/setup", json={
            "username": "admin", "password": "password123",
        })
        self.client.post("/api/v1/auth/login", json={
            "username": "admin", "password": "password123",
        })

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_conversation_and_streaming_chat(self):
        created = self.client.post("/api/v1/conversations", json={
            "title": "Support",
        })
        self.assertEqual(created.status_code, 200)
        conversation_id = created.json()["conversation_id"]
        self.assertEqual(self.client.get("/api/v1/conversations").status_code, 200)
        chat = self.client.post(
            f"/api/v1/conversations/{conversation_id}/chat",
            json={"content": "hello conversation"},
        )
        self.assertEqual(chat.status_code, 200)
        self.assertEqual(chat.json()["role"], "assistant")
        messages = self.client.get(
            f"/api/v1/conversations/{conversation_id}/messages"
        )
        self.assertEqual([item["role"] for item in messages.json()], ["user", "assistant"])
        stream = self.client.post(
            f"/api/v1/conversations/{conversation_id}/chat/stream",
            json={"content": "stream conversation"},
        )
        self.assertEqual(stream.status_code, 200)
        self.assertIn("run.started", stream.text)

    def test_system_kernel_and_model_selection(self):
        info = self.client.get("/api/v1/system/info")
        self.assertEqual(info.status_code, 200)
        self.assertIn("modules", info.json())
        self.assertEqual(self.client.get("/api/v1/system/config").status_code, 200)
        self.assertEqual(
            self.client.get("/api/v1/system/components").status_code,
            200,
        )
        kernel = self.client.get("/api/v1/kernel/status")
        self.assertEqual(kernel.status_code, 200)
        self.assertTrue(kernel.json()["started"])
        reconciled = self.client.post("/api/v1/kernel/reconcile")
        self.assertEqual(reconciled.status_code, 200)
        selected = self.client.post("/api/v1/models/select", json={
            "provider": "echo",
        })
        self.assertEqual(selected.status_code, 200)
        self.assertTrue(selected.json())

    def test_web_console_is_served(self):
        root = self.client.get("/", follow_redirects=True)
        self.assertEqual(root.status_code, 200)
        self.assertIn("VIRA", root.text)
        index = self.client.get("/app/index.html")
        self.assertEqual(index.status_code, 200)
        branding = self.client.get("/branding/vira-logo.svg")
        self.assertEqual(branding.status_code, 200)

    def test_system_logs_endpoint(self):
        response = self.client.get("/api/v1/system/logs", params={"limit": 20})
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), list)

    def test_global_search_endpoint(self):
        response = self.client.get("/api/v1/search", params={"q": "chat"})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["query"], "chat")
        self.assertGreaterEqual(payload["total"], 1)
        self.assertTrue(payload["groups"])
        empty = self.client.get("/api/v1/search", params={"q": ""})
        self.assertEqual(empty.json()["total"], 0)

    def test_console_shape_header_is_server_side(self):
        headers = {"x-vira-console": "1"}
        agents = self.client.get("/api/v1/agents", headers=headers)
        self.assertIn("agents", agents.json())
        self.assertIsInstance(agents.json()["agents"], list)
        plain = self.client.get("/api/v1/agents")
        self.assertIsInstance(plain.json(), list)
        models = self.client.get("/api/v1/models", headers=headers)
        self.assertIn("models", models.json())
        devices = self.client.get("/api/v1/devices", headers=headers)
        self.assertIn("devices", devices.json())

    def test_web_console_compatibility_endpoints(self):
        checks = (
            "/api/v1/chat/agents",
            "/api/v1/agents/catalog",
            "/api/v1/agents/chat",
            "/api/v1/agents/chat/versions",
            "/api/v1/agent-schedules",
            "/api/v1/admin/jobs",
            "/api/v1/kernel/components",
            "/api/v1/kernel/conformance",
            "/api/v1/ops/alerts",
            "/api/v1/system/orchestration",
            "/api/v1/knowledge/admin/overview",
            "/api/v1/knowledge/admin/retrieval-health",
            "/api/v1/knowledge/search?q=test",
            "/api/v1/workflows",
            "/api/v1/permissions",
        )
        for path in checks:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.post(
            "/api/v1/knowledge/items",
            json={"content": "browser knowledge"},
        ).status_code, 200)
        self.assertEqual(self.client.post("/api/v1/agents/profiles", json={
            "name": "custom/browser",
            "prompt": "Browser agent",
            "mode": "subagent",
            "policy": "chat",
            "max_steps": 3,
            "expose": "core.echo",
        }).status_code, 200)
        self.assertEqual(self.client.get("/app/agents").status_code, 200)
        self.assertEqual(self.client.get("/app/knowledge").status_code, 200)
        self.assertEqual(self.client.get("/app/overview").status_code, 200)
        self.assertEqual(self.client.get("/app/integrations").status_code, 200)
        self.assertEqual(self.client.get("/app/runs").status_code, 200)
        self.assertEqual(self.client.get("/app/audit").status_code, 200)
        self.assertEqual(self.client.get("/app/api").status_code, 200)
        self.assertEqual(self.client.get("/app/admin").status_code, 200)
        self.assertEqual(self.client.get("/app/account").status_code, 200)

    def test_route_group_parity(self):
        paths = set(self.app.openapi()["paths"])
        groups = {
            "conversations": "/api/v1/conversations",
            "conversation_chat": "/api/v1/conversations/{conversation_id}/chat",
            "system_info": "/api/v1/system/info",
            "kernel_status": "/api/v1/kernel/status",
            "models": "/api/v1/models",
            "model_select": "/api/v1/models/select",
            "mcp": "/api/v1/mcp/servers",
            "workflows": "/api/v1/workflows",
            "account": "/api/v1/account",
            "family": "/api/v1/family/households",
            "devices": "/api/v1/devices",
            "tools": "/api/v1/tools",
            "operations": "/api/v1/operations/backups",
        }
        for name, path in groups.items():
            with self.subTest(name=name):
                self.assertIn(path, paths)

    def test_cli_commands(self):
        config = {
            "server": {
                "data_dir": str(self.root / "cli-data"),
                "workspace_root": str(self.root / "cli-workspaces"),
                "storage_root": str(self.root / "cli-storage"),
            }
        }
        config_path = self.root / "config.yaml"
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
        doctor = commands.doctor(str(config_path))
        self.assertTrue(doctor.ok, doctor.summary)
        setup = commands.setup_check(str(config_path))
        self.assertTrue(setup.ok, setup.summary)
        migrated_path = self.root / "migrated.yaml"
        migrated = commands.config_migrate(str(config_path), str(migrated_path))
        self.assertTrue(migrated.ok)
        self.assertTrue(migrated_path.exists())
        explained = commands.policy_explain(
            str(config_path),
            "execute",
            "tool.execute",
            "core.echo",
        )
        self.assertTrue(explained.ok)
        self.assertIn("allow", explained.summary)


if __name__ == "__main__":
    unittest.main()
