"""Tool registry, catalog, executor, audit and API tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.identity.contracts import UserPrincipal
from vira_server.platform.settings import ServerSettings
from vira_server.security.contracts import PolicyRule
from vira_server.security.policy import PolicyEngine
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore
from vira_server.tools.contracts import ToolCall, ToolContext
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.packs import EchoTool, build_builtin_catalog, build_builtin_registry
from vira_server.tools.registry import ToolCatalog, ToolRegistryError
from vira_server.tools.store import ToolCallStore


class ToolRegistryTests(unittest.TestCase):
    def test_builtin_registry_and_catalog(self):
        registry = build_builtin_registry()
        self.assertIsNotNone(registry.resolve("core.echo"))
        catalog = build_builtin_catalog(registry)
        self.assertEqual(catalog.search("echo")[0].name, "core.echo")
        self.assertEqual(len(catalog.list()), 2)

    def test_duplicate_and_invalid_names(self):
        registry = build_builtin_registry()
        with self.assertRaises(ToolRegistryError):
            registry.register(registry.resolve("core.echo"))
        invalid = EchoTool()
        invalid.metadata = invalid.metadata.model_copy(update={"name": "invalid"})
        with self.assertRaises(ToolRegistryError):
            registry.register(invalid)


class ToolExecutorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.principal = UserPrincipal(
            user_id=1,
            public_id="public",
            username="admin",
            roles=("admin",),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _security(self, rules=()):
        return SecurityService(
            PolicyEngine(rules),
            ApprovalStore(self.database, self.registry),
            GrantStore(self.database, self.registry),
        )

    def test_allowed_tool_executes_and_audits(self):
        executor = ToolExecutor(
            build_builtin_registry(),
            self._security((
                PolicyRule(
                    rule_id="allow",
                    effect="allow",
                    capability="tool.execute",
                    resource_pattern="core.*",
                ),
            )),
            ToolCallStore(self.database, self.registry),
        )
        result = __import__("asyncio").run(executor.execute(
            ToolCall(call_id="call-1", name="core.echo", arguments={"text": "hello"}),
            ToolContext(principal=self.principal, user_id=1),
        ))
        self.assertTrue(result.envelope.ok)
        self.assertEqual(result.envelope.data["text"], "hello")
        calls = ToolCallStore(self.database, self.registry).list_calls(1)
        self.assertEqual(calls[0].status, "ok")

    def test_denied_tool_does_not_execute(self):
        executor = ToolExecutor(build_builtin_registry(), self._security())
        result = __import__("asyncio").run(executor.execute(
            ToolCall(call_id="call-1", name="core.echo", arguments={"text": "hello"}),
            ToolContext(principal=self.principal, user_id=1),
        ))
        self.assertFalse(result.envelope.ok)
        self.assertEqual(result.envelope.error.code, "tool.denied")

    def test_ask_tool_creates_approval(self):
        executor = ToolExecutor(
            build_builtin_registry(),
            self._security((
                PolicyRule(
                    rule_id="ask",
                    effect="ask",
                    capability="tool.execute",
                    resource_pattern="core.*",
                ),
            )),
        )
        result = __import__("asyncio").run(executor.execute(
            ToolCall(call_id="call-1", name="core.echo", arguments={"text": "hello"}),
            ToolContext(principal=self.principal, user_id=1),
        ))
        self.assertFalse(result.envelope.ok)
        self.assertEqual(result.envelope.error.code, "tool.approval_required")
        self.assertIn("approval_id", result.envelope.error.details)

    def test_invalid_arguments_return_tool_error(self):
        executor = ToolExecutor(
            build_builtin_registry(),
            self._security((
                PolicyRule(
                    rule_id="allow",
                    effect="allow",
                    capability="tool.execute",
                    resource_pattern="core.*",
                ),
            )),
        )
        result = __import__("asyncio").run(executor.execute(
            ToolCall(call_id="call-1", name="core.echo", arguments={}),
            ToolContext(principal=self.principal, user_id=1),
        ))
        self.assertEqual(result.envelope.error.code, "tool.invalid_arguments")


class ToolApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        self.client_context = TestClient(create_app(self.settings))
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

    def test_list_invoke_and_audit(self):
        listed = self.client.get("/api/v1/tools")
        self.assertEqual(listed.status_code, 200)
        names = [item["name"] for item in listed.json()]
        self.assertIn("core.echo", names)
        invoked = self.client.post("/api/v1/tools/core.echo/invoke", json={
            "arguments": {"text": "hello"},
        })
        self.assertEqual(invoked.status_code, 200)
        self.assertTrue(invoked.json()["ok"])
        self.assertEqual(invoked.json()["data"]["text"], "hello")
        calls = self.client.get("/api/v1/tools/calls")
        self.assertEqual(calls.status_code, 200)
        self.assertEqual(calls.json()[0]["tool_name"], "core.echo")

    def test_admin_sees_all_tool_calls(self):
        created = self.client.post("/api/v1/admin/users", json={
            "username": "member",
            "password": "memberpass123!",
            "role": "user",
        })
        self.assertEqual(created.status_code, 200)
        member_id = created.json()["user_id"]
        self.client.post("/api/v1/auth/logout")
        self.client.post("/api/v1/auth/login", json={
            "username": "member",
            "password": "memberpass123!",
        })
        invoked = self.client.post("/api/v1/tools/core.echo/invoke", json={
            "arguments": {"text": "MEMBER-TOOL-MARKER"},
        })
        self.assertTrue(invoked.json()["ok"])
        self.client.post("/api/v1/auth/logout")
        self.client.post("/api/v1/auth/login", json={
            "username": "admin",
            "password": "password123",
        })
        calls = self.client.get("/api/v1/tools/calls")
        self.assertEqual(calls.status_code, 200)
        call = next(
            item for item in calls.json() if item["user_id"] == member_id
        )
        self.assertEqual(call["arguments"]["text"], "MEMBER-TOOL-MARKER")

    def test_unknown_tool(self):
        invoked = self.client.post("/api/v1/tools/missing.tool/invoke", json={
            "arguments": {},
        })
        self.assertEqual(invoked.status_code, 200)
        self.assertEqual(invoked.json()["error"]["code"], "tool.unknown")


if __name__ == "__main__":
    unittest.main()
