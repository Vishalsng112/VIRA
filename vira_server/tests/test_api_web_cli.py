"""Conversation, system, web console, CLI and route parity tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml
from fastapi.testclient import TestClient
from httpx import Response

from vira_server.api.app import create_app
from vira_server.api.routes.web_compat import _knowledge_event_message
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

    def test_console_shape_preserves_login_cookie(self):
        self.client.cookies.clear()
        response = self.client.post(
            "/api/v1/auth/login",
            headers={"x-vira-console": "1"},
            json={"username": "admin", "password": "password123"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("vira_session", response.cookies)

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

    def test_component_health_and_conformance_are_populated(self):
        components: Response = self.client.get("/api/v1/system/components")
        self.assertEqual(components.status_code, 200)
        component_payload: dict = components.json()
        self.assertTrue(component_payload)

        kernel: Response = self.client.get("/api/v1/kernel/components")
        self.assertEqual(kernel.status_code, 200)
        self.assertTrue(kernel.json()["components"])

        conformance: Response = self.client.get("/api/v1/kernel/conformance")
        self.assertEqual(conformance.status_code, 200)
        payload: dict = conformance.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["component_count"], len(component_payload))
        self.assertEqual(payload["component_count"], len(payload["components"]))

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

    def test_compat_admin_routes_reject_non_admin(self):
        created = self.client.post("/api/v1/admin/users", json={
            "username": "viewer",
            "password": "viewerpass123!",
            "role": "user",
        })
        self.assertEqual(created.status_code, 200)
        self.client.post("/api/v1/auth/logout")
        login = self.client.post("/api/v1/auth/login", json={
            "username": "viewer",
            "password": "viewerpass123!",
        })
        self.assertEqual(login.status_code, 200)
        for path in ("/api/v1/admin/jobs", "/api/v1/ops/alerts"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(
                    response.json()["error"]["code"],
                    "forbidden.action",
                )

    def test_knowledge_event_stream_message_shape(self):
        written = self.client.post("/api/v1/knowledge/write", json={
            "content": "stream event marker",
        })
        self.assertEqual(written.status_code, 200)
        item_id = written.json()["item_id"]
        service = self.app.state.host.module("knowledge").service
        events = service.recent_events(100)
        event = next(item for item in events if item.item_id == item_id)
        message = _knowledge_event_message(event)
        self.assertTrue(message.startswith("data: "))
        payload = json.loads(message[len("data: "):].strip())
        self.assertEqual(payload["type"], "knowledge.written")
        self.assertEqual(payload["item_id"], item_id)

    def test_chat_assigns_default_workspace(self):
        chat = self.client.post("/api/v1/chat", json={"message": "hello"})
        self.assertEqual(chat.status_code, 200)
        workspaces = self.client.get(
            "/api/v1/workspaces", headers={"x-vira-console": "1"})
        self.assertEqual(workspaces.status_code, 200)
        items = workspaces.json()["workspaces"]
        self.assertTrue(items)
        self.assertIn("workspace_id", items[0])

    def test_approval_decision_route(self):
        rule = self.client.post("/api/v1/policy/rules", json={
            "rule_id": "ask-echo-decide",
            "effect": "ask",
            "capability": "tool.execute",
            "resource_pattern": "core.echo",
        })
        self.assertEqual(rule.status_code, 200)
        first = self.client.post("/api/v1/tools/core.echo/invoke", json={
            "arguments": {"text": "hello"},
        })
        approval_id = first.json()["error"]["details"]["approval_id"]
        decided = self.client.post(
            f"/api/v1/approvals/{approval_id}",
            json={"approved": True},
        )
        self.assertEqual(decided.status_code, 200)
        self.assertTrue(decided.json()["updated"])
        second = self.client.post("/api/v1/tools/core.echo/invoke", json={
            "arguments": {"text": "hello"},
            "approval_id": approval_id,
        })
        self.assertTrue(second.json()["ok"])

    def test_run_checkpoints_and_branching(self):
        run = self.client.post("/api/v1/agents/assistant/runs", json={
            "message": "checkpoint source",
        })
        self.assertEqual(run.status_code, 200)
        run_id = run.json()["run_id"]
        checkpoints = self.client.get(
            f"/api/v1/runs/{run_id}/checkpoints")
        self.assertEqual(checkpoints.status_code, 200)
        items = checkpoints.json()
        self.assertTrue(items)
        selected = next(
            item for item in items if item["reason"] == "model.response")
        branched = self.client.post(
            f"/api/v1/runs/{run_id}/checkpoints/"
            f"{selected['checkpoint_id']}/branch",
            json={"message": "branch instruction"},
        )
        self.assertEqual(branched.status_code, 200)
        payload = branched.json()
        self.assertEqual(payload["checkpoint_id"], selected["checkpoint_id"])
        self.assertEqual(payload["branch_of_run_id"], run_id)

    def test_tool_effects_and_undo_route(self):
        workspace = self.client.post("/api/v1/workspaces", json={
            "name": "Effect API",
        })
        workspace_id = workspace.json()["workspace_id"]
        for content in ("before", "after"):
            result = self.client.post(
                "/api/v1/tools/dev.write/invoke",
                json={
                    "arguments": {"path": "note.txt", "content": content},
                    "workspace": workspace_id,
                    "run_id": "effect-api-run",
                },
            )
            self.assertTrue(result.json()["ok"])
        effects = self.client.get(
            "/api/v1/tools/effects",
            params={"run_id": "effect-api-run"},
        )
        self.assertEqual(effects.status_code, 200)
        items = effects.json()
        self.assertEqual(len(items), 2)
        latest = items[0]
        self.assertTrue(latest["reversible"])
        undone = self.client.post(
            f"/api/v1/tools/effects/{latest['effect_id']}/undo"
        )
        self.assertEqual(undone.status_code, 200)
        self.assertTrue(undone.json()["undone"])
        restored = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/file",
            params={"path": "note.txt"},
        )
        self.assertEqual(restored.json()["content"], "before")

    def test_conversation_edit_revert_and_fork_routes(self):
        created = self.client.post("/api/v1/conversations", json={
            "title": "Branch test",
        })
        conversation_id = created.json()["conversation_id"]
        chat = self.client.post(
            f"/api/v1/conversations/{conversation_id}/chat",
            json={"content": "original question"},
        )
        self.assertEqual(chat.status_code, 200)
        messages = self.client.get(
            f"/api/v1/conversations/{conversation_id}/messages"
        ).json()
        self.assertEqual([item["role"] for item in messages], ["user", "assistant"])
        user_message = messages[0]
        assistant_message = messages[1]
        edited = self.client.post(
            f"/api/v1/conversations/{conversation_id}/messages/"
            f"{user_message['message_id']}/edit",
            json={"content": "edited question"},
        )
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.json()["content"], "edited question")
        active = self.client.get(
            f"/api/v1/conversations/{conversation_id}/messages"
        ).json()
        self.assertEqual([item["content"] for item in active], ["edited question"])
        branches = self.client.get(
            f"/api/v1/conversations/{conversation_id}/branches"
        ).json()
        self.assertEqual(len(branches), 2)
        reverted = self.client.post(
            f"/api/v1/conversations/{conversation_id}/messages/"
            f"{assistant_message['message_id']}/revert"
        )
        self.assertEqual(reverted.status_code, 200)
        restored = self.client.get(
            f"/api/v1/conversations/{conversation_id}/messages"
        ).json()
        self.assertEqual(
            [item["content"] for item in restored],
            ["original question", "Echo: original question"],
        )
        forked = self.client.post(
            f"/api/v1/conversations/{conversation_id}/fork",
            json={"message_id": assistant_message["message_id"]},
        )
        self.assertEqual(forked.status_code, 200)
        fork_id = forked.json()["conversation_id"]
        forked_messages = self.client.get(
            f"/api/v1/conversations/{fork_id}/messages"
        ).json()
        self.assertEqual(len(forked_messages), 2)

    def test_agent_strategy_profile_and_run_metrics(self):
        catalog = self.client.get("/api/v1/agents/catalog")
        self.assertEqual(catalog.status_code, 200)
        self.assertTrue(catalog.json()["items"])
        self.assertIn("strategy", catalog.json()["items"][0])
        created = self.client.post("/api/v1/agents/profiles", json={
            "name": "custom/metrics",
            "prompt": "Answer clearly.",
            "mode": "primary",
            "policy": "chat",
            "strategy": "auto",
            "max_steps": 3,
        })
        self.assertEqual(created.status_code, 200)
        items = self.client.get("/api/v1/agents/catalog").json()["items"]
        profile = next(
            item for item in items if item["name"] == "custom_metrics"
        )
        self.assertEqual(profile["strategy"], "auto")
        run = self.client.post(
            "/api/v1/agents/custom_metrics/runs",
            json={"message": "Hello"},
        )
        self.assertEqual(run.status_code, 200)
        run_id = run.json()["run_id"]
        metrics = self.client.get(f"/api/v1/runs/{run_id}/metrics")
        self.assertEqual(metrics.status_code, 200)
        payload = metrics.json()["metrics"]
        self.assertEqual(payload["strategy"], "direct")
        self.assertEqual(payload["strategy_source"], "auto")
        self.assertGreaterEqual(payload["model_calls"], 1)
        self.assertFalse(payload["partial"])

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
        with mock.patch.object(
            commands,
            "_check_sandbox",
            return_value=(True, {"backend": "test", "available": True}),
        ):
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

    def test_doctor_reports_llm_and_sandbox_failures(self):
        config = {
            "server": {
                "data_dir": str(self.root / "doctor-data"),
                "workspace_root": str(self.root / "doctor-workspaces"),
                "storage_root": str(self.root / "doctor-storage"),
                "default_llm_provider": "local",
                "llm_providers": {
                    "local": {
                        "type": "ollama",
                        "base_url": "http://127.0.0.1:1",
                        "models": ["missing:1b"],
                    },
                },
                "sandbox_backend": "nonexistent",
            }
        }
        config_path = self.root / "doctor-config.yaml"
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
        result = commands.doctor(str(config_path))
        self.assertFalse(result.ok)
        self.assertIn("llm", result.summary)
        self.assertIn("sandbox", result.summary)


if __name__ == "__main__":
    unittest.main()
