"""MCP connection, adapter, policy, registry and API tests."""

from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.core.contracts import ValidationError
from vira_server.identity.contracts import UserPrincipal
from vira_server.platform.settings import ServerSettings
from vira_server.security.contracts import PolicyRule
from vira_server.security.policy import PolicyEngine
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore
from vira_server.tools.contracts import ToolCall, ToolContext
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.mcp.contracts import (
    MCPPolicyRequest,
    MCPServerCreateRequest,
)
from vira_server.tools.mcp.manager import MCPManager
from vira_server.tools.mcp.policy import is_allowed
from vira_server.tools.packs import build_builtin_registry
from vira_server.tools.registry import ToolRegistryImpl
from vira_server.tools.schemas import describe_tools, provider_schemas
from vira_server.tools.store import ToolCallStore

SERVER_ARGS = ["-m", "vira_server.tools.mcp.servers.core"]


class MCPParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(
            data_dir=Path(self.tmp.name),
            mcp_connect_timeout=10,
            mcp_operation_timeout=10,
        )
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.ownership = build_ownership_registry()
        self.registry = ToolRegistryImpl()
        for name in build_builtin_registry().names():
            self.registry.register(build_builtin_registry().require(name))
        self.manager = MCPManager(
            self.database,
            self.ownership,
            self.registry,
            self.settings,
        )
        self.principal = UserPrincipal(
            user_id=1,
            public_id="public",
            username="admin",
            roles=("admin",),
        )

    def tearDown(self):
        self.manager.connections.clear()
        self.manager.adapters.clear()
        self.tmp.cleanup()

    def _server(self, name: str = "vira-core"):
        return self.manager.create_server(MCPServerCreateRequest(
            name=name,
            transport="stdio",
            command=sys.executable,
            args=tuple(SERVER_ARGS),
        ))

    def _executor(self):
        security = SecurityService(
            PolicyEngine((
                PolicyRule(
                    rule_id="allow-mcp",
                    effect="allow",
                    capability="external.tool",
                    resource_pattern="mcp_*",
                ),
            )),
            ApprovalStore(self.database, self.ownership),
            GrantStore(self.database, self.ownership),
        )
        return ToolExecutor(
            self.registry,
            security,
            ToolCallStore(self.database, self.ownership),
            timeout_seconds=10,
        )

    def test_stdio_round_trip_schema_and_catalog(self):
        async def flow():
            try:
                server = self._server()
                result = await self.manager.connect(server.server_id)
                self.assertEqual(result.status, "connected")
                self.assertEqual(result.tools, 2)
                tools = self.manager.all_tools()
                names = {tool.qualified_name for tool in tools}
                self.assertIn("mcp_vira_core.core_echo", names)
                echo = next(
                    tool for tool in tools
                    if tool.qualified_name == "mcp_vira_core.core_echo"
                )
                self.assertEqual(
                    echo.input_schema["properties"]["text"]["type"], "string"
                )
                descriptor = self.registry.require("mcp_vira_core.core_echo").describe()
                openai = provider_schemas("openai", describe_tools([
                    self.registry.require("mcp_vira_core.core_echo")
                ]))
                self.assertEqual(
                    openai[0]["function"]["name"], "mcp_vira_core.core_echo"
                )
                self.assertTrue(descriptor.metadata.capabilities)
                executed = await self._executor().execute(
                    ToolCall(
                        call_id="mcp-1",
                        name="mcp_vira_core.core_echo",
                        arguments={"text": "hello mcp"},
                    ),
                    ToolContext(principal=self.principal, user_id=1),
                )
                self.assertTrue(executed.envelope.ok, executed.envelope.error)
                self.assertEqual(executed.envelope.data["text"], "hello mcp")
            finally:
                await self.manager.close_all()

        asyncio.run(flow())

    def test_reconnect_after_connection_loss(self):
        async def flow():
            try:
                server = self._server()
                await self.manager.connect(server.server_id)
                connection = self.manager.connections[server.server_id]
                await connection.close()
                executed = await self._executor().execute(
                    ToolCall(
                        call_id="mcp-2",
                        name="mcp_vira_core.core_echo",
                        arguments={"text": "reconnected"},
                    ),
                    ToolContext(principal=self.principal, user_id=1),
                )
                self.assertTrue(executed.envelope.ok, executed.envelope.error)
                self.assertEqual(executed.envelope.data["text"], "reconnected")
            finally:
                await self.manager.close_all()

        asyncio.run(flow())

    def test_policy_permission_mapping(self):
        async def flow():
            try:
                server = self._server()
                await self.manager.connect(server.server_id)
                denied = self.manager.add_policy(server.server_id, MCPPolicyRequest(
                    subject_type="default",
                    subject_id="*",
                    allowed=False,
                ))
                result = await self._executor().execute(
                    ToolCall(
                        call_id="mcp-3",
                        name="mcp_vira_core.core_echo",
                        arguments={"text": "blocked"},
                    ),
                    ToolContext(principal=self.principal, user_id=1),
                )
                self.assertEqual(result.envelope.error.code, "mcp.denied")
                self.assertTrue(self.manager.delete_policy(
                    server.server_id, denied.policy_id
                ))
                stored = self.manager.get_server(server.server_id)
                self.assertTrue(is_allowed(
                    stored,
                    [],
                    "core.echo",
                    ToolContext(principal=self.principal, user_id=1),
                ))
            finally:
                await self.manager.close_all()

        asyncio.run(flow())

    def test_restart_reactivates_connected_servers(self):
        async def flow():
            server = self._server("persisted")
            await self.manager.connect(server.server_id)
            self.assertIsNotNone(
                self.registry.resolve("mcp_persisted.core_echo"))
            await self.manager.close_all()
            self.assertIsNone(
                self.registry.resolve("mcp_persisted.core_echo"))
            restored = MCPManager(
                self.database,
                self.ownership,
                self.registry,
                self.settings,
            )
            try:
                await restored.activate_all()
                self.assertIsNotNone(
                    self.registry.resolve("mcp_persisted.core_echo"))
            finally:
                await restored.close_all()

        asyncio.run(flow())

    def test_connection_failure_and_cleanup(self):
        async def flow():
            try:
                failed = self.manager.create_server(MCPServerCreateRequest(
                    name="broken",
                    transport="stdio",
                    command="/nonexistent/mcp-server",
                ))
                result = await self.manager.connect(failed.server_id)
                self.assertEqual(result.status, "error")
                self.assertTrue(result.error)
                with self.assertRaises(ValidationError):
                    await self.manager.list_tools(failed.server_id)
                working = self._server("working")
                await self.manager.connect(working.server_id)
                self.assertTrue(await self.manager.delete_server(working.server_id))
                self.assertIsNone(self.registry.resolve("mcp_working.core_echo"))
                self.assertFalse(await self.manager.delete_server(working.server_id))
            finally:
                await self.manager.close_all()

        asyncio.run(flow())


class MCPStructuredOutputTests(unittest.TestCase):
    def test_structured_output_matches_declared_schema(self):
        from types import SimpleNamespace

        from vira_server.tools.mcp.adapter import MCPToolAdapter

        class Connection:
            async def call_tool(self, name, arguments=None):
                return SimpleNamespace(
                    structured_content={"result": "page list"},
                    content=[],
                    is_error=False,
                )

        adapter = MCPToolAdapter(
            server_id="server-1",
            server_name="deepwiki",
            name="read_wiki_structure",
            qualified_name="mcp_deepwiki.read_wiki_structure",
            description="Read wiki structure",
            input_schema={"type": "object"},
            output_schema={
                "type": "object",
                "properties": {"result": {"type": "string"}},
                "required": ["result"],
            },
            connection=Connection(),
            policy_check=lambda name, context: True,
        )
        envelope = asyncio.run(adapter.invoke({}, ToolContext()))
        self.assertTrue(envelope.ok, envelope.error)
        self.assertEqual(envelope.data, {"result": "page list"})
        self.assertEqual(
            adapter.output_schema["properties"]["result"]["type"], "string")


class MCPApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(
            data_dir=Path(self.tmp.name),
            mcp_connect_timeout=10,
            mcp_operation_timeout=10,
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
        self.client.post("/api/v1/policy/rules", json={
            "rule_id": "allow-mcp",
            "effect": "allow",
            "capability": "external.tool",
            "resource_pattern": "mcp_*",
        })

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_server_registry_connect_tools_and_policies(self):
        created = self.client.post("/api/v1/mcp/servers", json={
            "name": "vira-core",
            "transport": "stdio",
            "command": sys.executable,
            "args": SERVER_ARGS,
        })
        self.assertEqual(created.status_code, 200)
        server_id = created.json()["server_id"]
        self.assertEqual(self.client.get("/api/v1/mcp/servers").status_code, 200)
        connected = self.client.post(f"/api/v1/mcp/servers/{server_id}/connect")
        self.assertEqual(connected.status_code, 200)
        self.assertEqual(connected.json()["status"], "connected")
        tools = self.client.get(f"/api/v1/mcp/servers/{server_id}/tools")
        self.assertEqual(tools.status_code, 200)
        echo = next(
            item for item in tools.json()
            if item["name"] == "core.echo"
        )
        invoked = self.client.post(
            f"/api/v1/tools/{echo['qualified_name']}/invoke",
            json={"arguments": {"text": "api mcp"}},
        )
        self.assertTrue(invoked.json()["ok"])
        self.assertEqual(invoked.json()["data"]["text"], "api mcp")
        policy = self.client.post(f"/api/v1/mcp/servers/{server_id}/policies", json={
            "subject_type": "default",
            "subject_id": "*",
            "allowed": False,
        })
        self.assertEqual(policy.status_code, 200)
        blocked = self.client.post(
            f"/api/v1/tools/{echo['qualified_name']}/invoke",
            json={"arguments": {"text": "blocked"}},
        )
        self.assertEqual(blocked.json()["error"]["code"], "mcp.denied")
        self.assertTrue(self.client.delete(
            f"/api/v1/mcp/servers/{server_id}/policies/{policy.json()['policy_id']}"
        ).json()["deleted"])
        refreshed = self.client.post(f"/api/v1/mcp/servers/{server_id}/refresh")
        self.assertEqual(refreshed.json()["status"], "connected")
        self.assertTrue(self.client.delete(
            f"/api/v1/mcp/servers/{server_id}"
        ).json()["deleted"])

    def test_mcp_configuration_requires_admin(self):
        self.client.post("/api/v1/auth/logout")
        self.client.post("/api/v1/auth/login", json={
            "username": "admin", "password": "password123",
        })
        self.client.post("/api/v1/admin/users", json={
            "username": "member", "password": "password123", "role": "user",
        })
        self.client.post("/api/v1/auth/logout")
        self.client.post("/api/v1/auth/login", json={
            "username": "member", "password": "password123",
        })
        listed = self.client.get("/api/v1/mcp/servers")
        self.assertEqual(listed.status_code, 403)
        self.assertEqual(listed.json()["error"]["code"], "forbidden.action")
        tools = self.client.get("/api/v1/mcp/tools")
        self.assertEqual(tools.status_code, 200)
        response = self.client.post("/api/v1/mcp/servers", json={
            "name": "denied",
            "command": sys.executable,
            "args": SERVER_ARGS,
        })
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
