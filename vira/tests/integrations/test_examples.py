"""Complete plugin and MCP examples must load, register and actually work."""
import asyncio
import json
import re
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from vira.agent.profiles.loader import load_definitions
from vira.tests.support import FakeAgentRegistry
from vira.identity.auth import database
from vira.integrations.plugins.manager import PluginManager
from vira.tools.mcp.connection import MCPServerConnection
from vira.tools.core.registry import ToolRegistry

ROOT = Path(__file__).resolve().parents[3]


class _EventBus:
    def __init__(self):
        self.handlers = {}

    def subscribe(self, event_type, handler):
        self.handlers.setdefault(event_type, []).append(handler)

    def unsubscribe(self, event_type, handler):
        handlers = self.handlers.get(event_type, [])
        if handler in handlers:
            handlers.remove(handler)


class _Orchestrator:
    def __init__(self):
        self.tool_registry = ToolRegistry()
        self.registry = FakeAgentRegistry()
        self.runtime = None


class _Kernel:
    def __init__(self):
        self.event_bus = _EventBus()
        self.agent_service = _Orchestrator()

    def register_sensor(self, name, factory):
        pass


class ExamplePluginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "examples.sqlite3"
        database.init_db()
        self.kernel = _Kernel()
        self.manager = PluginManager(
            str(ROOT / "examples" / "plugins"),
            kernel=self.kernel,
            config=None,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_all_examples_load_and_register(self):
        asyncio.run(self.manager.load_plugins())
        status = self.manager.status()
        self.assertEqual(status["loaded"], 3, self.manager.list_plugins())
        ids = {item["id"] for item in self.manager.list_plugins()}
        self.assertTrue({
            "example.hello-world",
            "example.reading-list",
            "example.focus-budget",
        } <= ids)

        tools = set(self.kernel.agent_service.tool_registry.list())
        self.assertTrue({
            "example.word_count", "example.reading_list", "example.reading_add", "example.focus_budget",
        } <= tools)
        self.assertEqual(len(self.manager.collect_routers()), 3)
        self.assertIn("reading_coach", load_definitions())
        self.assertIn("device.focus.session", self.kernel.event_bus.handlers)

    def test_reading_list_tool_round_trip(self):
        asyncio.run(self.manager.load_plugins())
        registry = self.kernel.agent_service.tool_registry
        add = registry.get("example.reading_add")
        listing = registry.get("example.reading_list")
        added = asyncio.run(add.execute(title="Designing Data-Intensive Applications",
                                        url="https://example.com/ddia"))
        self.assertFalse(added.is_error)
        result = asyncio.run(listing.execute())
        self.assertFalse(result.is_error)
        self.assertIn("Data-Intensive", result.content[0].text)

    def test_documented_plugin_sdk_example_is_executable(self):
        """The code in docs/dev/plugin-sdk.md must load as a real plugin."""
        doc = (ROOT / "docs" / "dev" / "plugin-sdk.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```python\n(.*?)```", doc, re.DOTALL)
        tool_block = next(block for block in blocks if "class ForecastTool" in block)
        agent_block = next(
            block for block in blocks
            if "weather_brief" in block and "register_agent_definition" in block
        )
        self.assertIn('namespace = "acme"', tool_block)
        self.assertIn('name = "forecast"', tool_block)
        self.assertIn('expose=["acme.forecast"]', agent_block)

        with tempfile.TemporaryDirectory() as tmp:
            plugin_dir = Path(tmp) / "acme_weather"
            plugin_dir.mkdir()
            (plugin_dir / "vira-plugin.json").write_text(json.dumps({
                "id": "acme.weather",
                "name": "Weather Tools",
                "version": "1.2.0",
                "api_version": "1",
                "description": "Weather lookup and forecasts.",
                "entrypoint": "plugin.py:WeatherPlugin",
                "permissions": ["tools.register", "agents.register"],
            }), encoding="utf-8")
            (plugin_dir / "plugin.py").write_text(
                tool_block
                + "\nfrom vira.sdk.plugin_api import Plugin\n\n"
                + "class WeatherPlugin(Plugin):\n"
                + "    async def setup(self, ctx):\n"
                + "        ctx.register_tool(ForecastTool())\n"
                + textwrap.indent(agent_block, "        ")
                + "\n",
                encoding="utf-8",
            )

            manager = PluginManager(str(tmp), kernel=self.kernel, config=None)
            try:
                asyncio.run(manager.load_plugins())
                registry = self.kernel.agent_service.tool_registry
                self.assertIn("acme.forecast", registry.list())
                result = asyncio.run(registry.get("acme.forecast").execute(city="Pune"))
                payload = json.loads(result.content[0].text)
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["data"]["text"], "Sunny in Pune")

                definitions = load_definitions()
                self.assertIn("weather_brief", definitions)
                self.assertEqual(definitions["weather_brief"].expose, ["acme.forecast"])
            finally:
                asyncio.run(manager.stop_all())

    def test_focus_budget_tool_and_event(self):
        asyncio.run(self.manager.load_plugins())
        tool = self.kernel.agent_service.tool_registry.get("example.focus_budget")
        result = asyncio.run(tool.execute())
        self.assertIn("focus minutes", result.content[0].text)

        handler = self.kernel.event_bus.handlers["device.focus.session"][0]
        event = type("Event", (), {"data": {"payload": {"duration_seconds": 600}}})
        asyncio.run(handler(event))
        result = asyncio.run(tool.execute())
        self.assertIn("10 focus minutes", result.content[0].text)


class ExampleMcpServerTests(unittest.TestCase):
    def test_notes_server_handshake_and_tools(self):
        connection = MCPServerConnection.stdio(
            name="notes-example",
            command=sys.executable,
            args=[str(ROOT / "examples" / "mcp" / "notes_server.py")],
            env={"PYTHONPATH": str(ROOT)},
        )

        async def exercise():
            await connection.connect()
            try:
                tools = await connection.session.list_tools()
                names = {tool.name for tool in tools.tools}
                self.assertTrue({"notes_save", "notes_list", "notes_search"} <= names)
                saved = await connection.session.call_tool(
                    "notes_save", {"title": "Example note", "body": "hello from MCP"})
                self.assertIn("saved note", saved.content[0].text)
                listed = await connection.session.call_tool(
                    "notes_list", {"limit": 10})
                self.assertIn("Example note", listed.content[0].text)
                found = await connection.session.call_tool(
                    "notes_search", {"query": "hello"})
                self.assertIn("Example note", found.content[0].text)
            finally:
                await connection.close()

        asyncio.run(exercise())

    def test_office_server_handshake_and_reads(self):
        from datetime import datetime, timezone
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        office = Path(tmp.name)
        today = datetime.now(timezone.utc).date().isoformat()
        (office / "emails.json").write_text(json.dumps([
            {"from": "sam@example.com", "subject": "Review plan",
             "body": "Can you review?", "link": "https://mail.example/1"}
        ]), encoding="utf-8")
        (office / "calendar.json").write_text(json.dumps({"events": [
            {"title": "Standup", "start": f"{today}T09:00:00+00:00",
             "end": f"{today}T09:15:00+00:00"}
        ]}), encoding="utf-8")
        (office / "tasks.json").write_text(json.dumps({"tasks": [
            {"title": "Pay invoice", "due": f"{today}T17:00:00+00:00"}
        ]}), encoding="utf-8")
        connection = MCPServerConnection.stdio(
            name="office-example",
            command=sys.executable,
            args=[str(ROOT / "examples" / "mcp" / "office_server.py")],
            env={"PYTHONPATH": str(ROOT), "VIRA_OFFICE_DIR": str(office)},
        )

        async def exercise():
            await connection.connect()
            try:
                tools = await connection.session.list_tools()
                names = {tool.name for tool in tools.tools}
                self.assertTrue({"email_inbox", "calendar_today", "tasks_due"} <= names)
                email = await connection.session.call_tool("email_inbox", {"limit": 5})
                self.assertIn("Review plan", email.content[0].text)
                calendar = await connection.session.call_tool("calendar_today", {})
                self.assertIn("Standup", calendar.content[0].text)
                tasks = await connection.session.call_tool("tasks_due", {"days": 7})
                self.assertIn("Pay invoice", tasks.content[0].text)
            finally:
                await connection.close()

        asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
