"""Tests for the domain tool packs and their MCP entrypoints."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from vira.tooling import ServerManifest, ToolContext, ToolRegistry, build_server
from vira.tooling.servers.runtime import TOOLS as RUNTIME_TOOLS
from vira.tooling.servers.workspace import TOOLS as WORKSPACE_TOOLS
from vira.mcp.connection import MCPConnectionError, MCPServerConnection

ROOT = Path(__file__).resolve().parents[2]

# One real stdio smoke call per shipped domain. The web and vira calls fail on
# purpose: they prove the tool executes across the MCP boundary without
# depending on the public internet or a populated database.
DOMAIN_SMOKE = {
    "web": {
        "module": "vira.mcp.servers.web.server",
        "tools": {"search", "browse", "research"},
        "call": ("browse", {"url": "http://127.0.0.1:9/"}),
        "error": "web_browse_failed",
    },
    "runtime": {
        "module": "vira.mcp.servers.runtime.server",
        "tools": {"run"},
        "call": ("run", {"command": ["whoami"]}),
    },
    "workspace": {
        "module": "vira.mcp.servers.workspace.server",
        "tools": {"edit_file", "glob", "list_directory", "make_directory",
                  "read_file", "search_files", "write_file"},
        "call": ("write_file", {"path": "hello.txt", "content": "hello"}),
    },
    "database": {
        "module": "vira.mcp.servers.database.server",
        "tools": {"tables", "schema", "examples", "account_summary", "query"},
        "call": ("examples", {}),
    },
    "vira": {
        "module": "vira.mcp.servers.vira_core.server",
        "tools": {"context", "insights", "chat_statistics", "knowledge_search",
                  "knowledge_write", "rag_search"},
        "call": ("knowledge_search", {"query": "notes"}),
        "error": "auth_required",
        "env": {"VIRA_CALLER_USER_ID": ""},
    },
}


class WorkspaceToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.tools = {tool.qualified_name(): tool for tool in WORKSPACE_TOOLS}

    def tearDown(self):
        self.temp.cleanup()

    def _ctx(self):
        return ToolContext(user_id=1, workspace_root=str(self.root))

    async def test_write_read_list_and_search(self):
        write = self.tools["workspace.write_file"]()
        result = await write.invoke({"path": "src/a.txt", "content": "hello world"}, self._ctx())
        self.assertTrue(result.ok)
        read = await self.tools["workspace.read_file"]().invoke({"path": "src/a.txt"}, self._ctx())
        self.assertEqual(read.data.content, "hello world")
        listing = await self.tools["workspace.list_directory"]().invoke({"path": "src"}, self._ctx())
        self.assertEqual(listing.data.entries[0].path, "src/a.txt")
        search = await self.tools["workspace.search_files"]().invoke({"pattern": "world"}, self._ctx())
        self.assertEqual(search.data.matches[0].line, 1)

    async def test_edit_file_replaces_one_exact_match(self):
        await self.tools["workspace.write_file"]().invoke(
            {"path": "app.py", "content": "timeout = 60\n"}, self._ctx())
        result = await self.tools["workspace.edit_file"]().invoke(
            {"path": "app.py", "old_string": "60", "new_string": "30"}, self._ctx())
        self.assertTrue(result.ok)
        self.assertEqual(result.data.replacements, 1)
        read = await self.tools["workspace.read_file"]().invoke(
            {"path": "app.py"}, self._ctx())
        self.assertEqual(read.data.content, "timeout = 30\n")

    async def test_edit_file_rejects_ambiguous_or_missing_text(self):
        await self.tools["workspace.write_file"]().invoke(
            {"path": "app.py", "content": "x = 1\nx = 1\n"}, self._ctx())
        ambiguous = await self.tools["workspace.edit_file"]().invoke(
            {"path": "app.py", "old_string": "x = 1", "new_string": "x = 2"},
            self._ctx())
        self.assertFalse(ambiguous.ok)
        self.assertEqual(ambiguous.error.code, "not_unique")
        missing = await self.tools["workspace.edit_file"]().invoke(
            {"path": "app.py", "old_string": "nope", "new_string": "x"}, self._ctx())
        self.assertFalse(missing.ok)
        self.assertEqual(missing.error.code, "not_found")

    async def test_glob_finds_nested_files_and_skips_hidden(self):
        (self.root / "src" / "pkg").mkdir(parents=True)
        (self.root / "src" / "pkg" / "a.py").write_text("a", encoding="utf-8")
        (self.root / "src" / ".hidden.py").write_text("h", encoding="utf-8")
        result = await self.tools["workspace.glob"]().invoke(
            {"pattern": "**/*.py"}, self._ctx())
        self.assertTrue(result.ok)
        self.assertEqual([entry.path for entry in result.data.matches],
                         ["src/pkg/a.py"])

    async def test_glob_pattern_cannot_escape(self):
        result = await self.tools["workspace.glob"]().invoke(
            {"pattern": "../*.py"}, self._ctx())
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, "path_escape")

    async def test_path_escape_is_rejected(self):
        result = await self.tools["workspace.read_file"]().invoke(
            {"path": "../outside"}, self._ctx())
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, "path_escape")


class RuntimeToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_shell_chaining(self):
        result = await RUNTIME_TOOLS[0]().invoke({"command": "pwd; whoami"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, "unsafe_command")

    async def test_runs_safe_read_only_command(self):
        result = await RUNTIME_TOOLS[0]().invoke({"command": ["whoami"]})
        self.assertTrue(result.ok)
        self.assertEqual(result.data.exit_code, 0)


FLAKY_SERVER = textwrap.dedent(
    """
    import asyncio
    import os
    import pathlib

    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

    marker = pathlib.Path(os.environ["MCP_CRASH_MARKER"])
    always = os.environ.get("MCP_ALWAYS_CRASH") == "1"

    async def list_tools(_context, _params):
        return ListToolsResult(tools=[Tool(
            name="ping",
            description="Return pong.",
            input_schema={"type": "object", "properties": {}},
        )])

    async def call_tool(_context, params):
        if always or not marker.exists():
            marker.write_text("crashed", encoding="utf-8")
            os._exit(1)
        return CallToolResult(content=[TextContent(type="text", text="pong")])

    server = Server(
        "flaky",
        version="1.0",
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )

    async def main():
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    asyncio.run(main())
    """
).strip()


class McpServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_build_server_lists_domain_tools(self):
        server, registry = build_server(
            ServerManifest(id="workspace", title="Workspace", description="Files", category="workspace"),
            WORKSPACE_TOOLS,
        )
        self.assertEqual(
            registry.list(),
            [
                "workspace.edit_file",
                "workspace.glob",
                "workspace.list_directory",
                "workspace.make_directory",
                "workspace.read_file",
                "workspace.search_files",
                "workspace.write_file",
            ],
        )

    async def test_real_stdio_server_lists_and_calls_every_domain(self):
        with tempfile.TemporaryDirectory() as tmp:
            for domain, case in DOMAIN_SMOKE.items():
                with self.subTest(domain=domain):
                    env = {
                        **os.environ,
                        "PYTHONPATH": str(ROOT),
                        "VIRA_WORKSPACE_ROOT": tmp,
                        "VIRA_CALLER_USER_ID": "1",
                        **case.get("env", {}),
                    }
                    connection = MCPServerConnection.stdio(
                        domain,
                        sys.executable,
                        ["-m", case["module"]],
                        env=env,
                    )
                    async with connection:
                        tools = await connection.session.list_tools()
                        names = {tool.name for tool in tools.tools}
                        self.assertEqual(names, case["tools"], domain)

                        name, arguments = case["call"]
                        call = await connection.session.call_tool(name, arguments)
                        envelope = json.loads(call.content[0].text)
                        if case.get("error"):
                            self.assertFalse(envelope["ok"], domain)
                            self.assertEqual(envelope["error"]["code"], case["error"], domain)
                        else:
                            self.assertTrue(envelope["ok"], envelope)
                        if domain == "workspace":
                            self.assertEqual(envelope["data"]["path"], "hello.txt")


class McpRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def _flaky_connection(self, always: bool = False) -> MCPServerConnection:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        script = root / "flaky_server.py"
        script.write_text(FLAKY_SERVER, encoding="utf-8")
        env = {
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "MCP_CRASH_MARKER": str(root / "crashed.marker"),
        }
        if always:
            env["MCP_ALWAYS_CRASH"] = "1"
        return MCPServerConnection.stdio(
            "flaky",
            sys.executable,
            [str(script)],
            env=env,
            connect_timeout=5,
            operation_timeout=5,
        )

    async def test_crashed_server_reconnects_and_the_tool_succeeds(self):
        connection = self._flaky_connection()
        registry = ToolRegistry()
        await registry.register_mcp_server(connection)
        try:
            result = await registry.get("flaky.ping").execute()
        finally:
            await connection.close()
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertEqual(result.content[0].text, "pong")

    async def test_failed_reconnect_returns_a_retryable_structured_error(self):
        connection = self._flaky_connection(always=True)
        registry = ToolRegistry()
        await registry.register_mcp_server(connection)
        try:
            result = await registry.get("flaky.ping").execute()
        finally:
            await connection.close()
        self.assertTrue(result.is_error)
        self.assertIn("Retry", result.content[0].text)
        self.assertEqual(result.structured_content["error"]["code"], "mcp_unavailable")
        self.assertTrue(result.structured_content["error"]["retryable"])
        self.assertTrue(result.structured_content["error"]["next_steps"])

    async def test_initialization_timeout_is_bounded(self):
        connection = MCPServerConnection.stdio(
            "slow",
            sys.executable,
            ["-c", "import time; time.sleep(5)"],
            env={**os.environ, "PYTHONPATH": str(ROOT)},
            connect_timeout=0.2,
            operation_timeout=0.2,
        )
        with self.assertRaises(MCPConnectionError) as raised:
            await connection.connect()
        await connection.close()
        self.assertIn("initialize", str(raised.exception))
        self.assertIn("0.2s", str(raised.exception))
