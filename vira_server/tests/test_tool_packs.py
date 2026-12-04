"""Built-in pack manifests, contracts and offline tool scenarios."""

from __future__ import annotations

import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path

from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.devices.service import DeviceService
from vira_server.devices.store import DeviceStore
from vira_server.execution.contracts import WorkspaceCreateRequest
from vira_server.execution.service import SandboxService, WorkspaceService
from vira_server.execution.store import ExecutionStore
from vira_server.identity.contracts import UserPrincipal
from vira_server.knowledge.contracts import KnowledgeCreateRequest
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.settings import ServerSettings
from vira_server.security.policy import PolicyEngine
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore
from vira_server.tools.contracts import (
    ToolCall,
    ToolContext,
    ToolPackManifest,
)
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.packs import PackServices, build_builtin_registry, build_pack_manifests
from vira_server.tools.packs.web import WebService
from vira_server.tools.policy_defaults import read_only_policy_rules
from vira_server.tools.store import ToolCallStore, ToolEffectStore


class PackParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = ServerSettings(
            data_dir=self.root / "data",
            workspace_root=self.root / "workspaces",
            storage_root=self.root / "storage",
            sandbox_backend="host",
        )
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.ownership = build_ownership_registry()
        execution = ExecutionStore(self.database, self.ownership)
        self.workspaces = WorkspaceService(execution, self.settings)
        self.sandboxes = SandboxService(execution, self.workspaces, self.settings)
        self.knowledge = KnowledgeService(
            KnowledgeStore(self.database, self.ownership),
            MemoryStore(self.database, self.ownership),
            DocumentStore(self.database, self.ownership),
        )
        self.devices = DeviceService(
            DeviceStore(self.database, self.ownership),
            self.settings,
        )

        async def fetcher(url, headers):
            if "duckduckgo" in url:
                return (
                    200,
                    '<a class="result__a" href="https://example.com/page">'
                    "Example result</a>",
                    "text/html",
                )
            return (
                200,
                "<html><title>Example page</title><body>Hello web page</body></html>",
                "text/html",
            )

        self.web = WebService(self.settings, fetcher)
        self.pack_db = self.root / "pack.db"
        with sqlite3.connect(self.pack_db) as connection:
            connection.execute(
                "CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"
            )
            connection.execute("INSERT INTO items (name) VALUES ('alpha')")
        self.services = PackServices(
            settings=self.settings.model_copy(update={
                "tool_database_path": str(self.pack_db),
            }),
            workspaces=self.workspaces,
            sandboxes=self.sandboxes,
            knowledge=self.knowledge,
            devices=self.devices,
            database=self.database,
            web=self.web,
        )
        self.registry = build_builtin_registry(self.services)
        self.principal = UserPrincipal(
            user_id=1,
            public_id="public",
            username="admin",
            roles=("admin",),
        )
        self.security = SecurityService(
            PolicyEngine(read_only_policy_rules()),
            ApprovalStore(self.database, self.ownership),
            GrantStore(self.database, self.ownership),
        )
        self.effects = ToolEffectStore(self.database, self.ownership)
        self.executor = ToolExecutor(
            self.registry,
            self.security,
            ToolCallStore(self.database, self.ownership),
            effects=self.effects,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _call(self, name: str, arguments: dict, workspace: str | None = None):
        tool = self.registry.require(name)
        return asyncio.run(tool.invoke(
            arguments,
            ToolContext(
                principal=self.principal,
                user_id=1,
                workspace=workspace,
            ),
        ))

    def test_manifests_and_read_only_policy_defaults(self):
        manifests = build_pack_manifests()
        names = {
            name for manifest in manifests for name in manifest.tools
        }
        actual = {item.name for item in self.registry.list_tools()}
        self.assertEqual(names, actual)
        for manifest in manifests:
            self.assertIsInstance(manifest, ToolPackManifest)
            self.assertTrue(manifest.tools)
            for name in manifest.read_only_tools:
                self.assertIn(name, actual)
        capabilities = {
            rule.capability for rule in read_only_policy_rules()
        }
        for capability in (
            "web.read", "workspace.read", "database.read",
            "knowledge.read", "vira.read", "execution.read",
            "execution.manage", "execution.write", "workspace.write",
            "external.tool",
        ):
            self.assertIn(capability, capabilities)
        effects = {
            (rule.capability, rule.effect)
            for rule in read_only_policy_rules()
        }
        self.assertIn(("execution.manage", "ask"), effects)
        self.assertIn(("workspace.write", "allow"), effects)
        self.assertIn(("execution.run", "allow"), effects)

    def test_workspace_write_effect_can_be_undone(self):
        workspace = self.workspaces.create(WorkspaceCreateRequest(
            user_id=1,
            name="Effects",
        ))
        context = ToolContext(
            principal=self.principal,
            user_id=1,
            workspace=workspace.workspace_id,
            run_id="effect-run",
        )
        first = asyncio.run(self.executor.execute(ToolCall(
            call_id="write-1",
            name="workspace.write",
            arguments={"path": "note.txt", "content": "before"},
        ), context))
        self.assertTrue(first.envelope.ok)
        second = asyncio.run(self.executor.execute(ToolCall(
            call_id="write-2",
            name="workspace.write",
            arguments={"path": "note.txt", "content": "after"},
        ), context))
        self.assertTrue(second.envelope.ok)
        effects = self.effects.list(run_id="effect-run")
        self.assertEqual(len(effects), 2)
        latest = effects[0]
        self.assertTrue(latest.reversible)
        self.assertEqual(latest.target, "note.txt")
        self.assertEqual(latest.before_state["content"], "before")
        undone = self.executor.undo_effect(latest.effect_id, context)
        self.assertTrue(undone.undone)
        restored = self.workspaces.read_file(
            workspace.workspace_id, 1, "note.txt")
        self.assertEqual(restored.content, "before")
        self.assertEqual(self.effects.get(latest.effect_id).status, "undone")

    def test_shell_effect_is_irreversible(self):
        workspace = self.workspaces.create(WorkspaceCreateRequest(
            user_id=1,
            name="ShellEffects",
        ))
        context = ToolContext(
            principal=self.principal,
            user_id=1,
            workspace=workspace.workspace_id,
            run_id="shell-effect",
        )
        result = asyncio.run(self.executor.execute(ToolCall(
            call_id="shell-1",
            name="shell.run",
            arguments={"command": "echo effect"},
        ), context))
        self.assertTrue(result.envelope.ok)
        effect = self.effects.list(run_id="shell-effect")[0]
        self.assertFalse(effect.reversible)
        undo = self.executor.undo_effect(effect.effect_id, context)
        self.assertFalse(undo.undone)

    def test_web_tools(self):
        searched = self._call("web.search", {"query": "vira"})
        self.assertTrue(searched.ok)
        self.assertEqual(searched.data["results"][0]["url"], "https://example.com/page")
        browsed = self._call("web.browse", {"url": "https://example.com/page"})
        self.assertTrue(browsed.ok)
        self.assertIn("Hello web page", browsed.data["page"]["text"])
        researched = self._call("web.research", {"query": "vira", "limit": 1})
        self.assertTrue(researched.ok)
        self.assertIn("Hello web page", researched.data["pages"][0]["text"])

    def test_workspace_tools(self):
        workspace = self.workspaces.create(
            WorkspaceCreateRequest(user_id=1, name="Pack")
        )
        written = self._call("workspace.write", {
            "path": "src/main.py",
            "content": "print('pack')",
        }, workspace.workspace_id)
        self.assertTrue(written.ok, written.error)
        read = self._call("workspace.read", {
            "path": "src/main.py",
        }, workspace.workspace_id)
        self.assertIn("pack", read.data["file"]["content"])
        listed = self._call("workspace.list", {}, workspace.workspace_id)
        self.assertTrue(any(
            item["path"] == "src/main.py" for item in listed.data["entries"]
        ))
        searched = self._call("workspace.search", {
            "query": "pack",
        }, workspace.workspace_id)
        self.assertTrue(searched.data["results"])
        globbed = self._call("workspace.glob", {
            "pattern": "src/*.py",
        }, workspace.workspace_id)
        self.assertTrue(any(
            item["path"] == "src/main.py" for item in globbed.data["entries"]
        ))

    def test_shell_and_sandbox_tools(self):
        workspace = self.workspaces.create(
            WorkspaceCreateRequest(user_id=1, name="Shell")
        )
        run = self._call("shell.run", {
            "command": "echo pack-shell",
        }, workspace.workspace_id)
        self.assertTrue(run.ok, run.error)
        self.assertEqual(run.data["job"]["status"], "succeeded")
        self.assertIn("pack-shell", run.data["job"]["output"])
        created = self._call("sandbox.create", {}, workspace.workspace_id)
        sandbox_id = created.data["sandbox"]["sandbox_id"]
        written = self._call("sandbox.write", {
            "sandbox_id": sandbox_id,
            "path": "note.txt",
            "content": "hello",
        })
        self.assertTrue(written.ok, written.error)
        read = self._call("sandbox.read", {
            "sandbox_id": sandbox_id,
            "path": "note.txt",
        })
        self.assertEqual(read.data["file"]["content"], "hello")
        stopped = self._call("sandbox.stop", {"sandbox_id": sandbox_id})
        self.assertTrue(stopped.data["stopped"])

    def test_database_tools(self):
        tables = self._call("database.tables", {})
        self.assertIn("items", [item["name"] for item in tables.data["tables"]])
        schema = self._call("database.schema", {"table": "items"})
        self.assertIn("name", [item["name"] for item in schema.data["columns"]])
        queried = self._call("database.query", {
            "sql": "SELECT * FROM items",
        })
        self.assertEqual(queried.data["rows"][0]["name"], "alpha")
        denied = self._call("database.query", {
            "sql": "DELETE FROM items",
        })
        self.assertEqual(denied.error.code, "tool.failed")
        examples = self._call("database.examples", {})
        self.assertTrue(examples.data["examples"])

    def test_knowledge_and_vira_tools(self):
        written = self.knowledge.write(
            KnowledgeCreateRequest(content="Packing keeps facts durable"),
            user_id=1,
        )
        searched = self._call("knowledge.search", {"text": "packing"})
        self.assertTrue(searched.data["results"])
        self.assertEqual(searched.data["results"][0]["item"]["item_id"], written.item_id)
        context = self._call("vira.context", {})
        self.assertEqual(context.data["knowledge_items"], 1)
        insights = self._call("vira.insights", {})
        self.assertIn("devices", insights.data["fleet"])
        stats = self._call("vira.chat_stats", {})
        self.assertIn("tool_calls", stats.data)
        verify = self._call("vira.verify", {})
        self.assertTrue(verify.data["healthy"], verify.data["checks"])

    def test_offline_benchmark_scenarios(self):
        workspace = self.workspaces.create(
            WorkspaceCreateRequest(user_id=1, name="Benchmark")
        )
        self.knowledge.write(
            KnowledgeCreateRequest(content="The release codename is Aurora"),
            user_id=1,
        )
        self._call("workspace.write", {
            "path": "notes.txt",
            "content": "aurora release notes",
        }, workspace.workspace_id)
        scenarios = [
            ("vira.context", {}, None),
            ("knowledge.search", {"text": "release codename"}, None),
            ("workspace.search", {"query": "aurora"}, workspace.workspace_id),
            ("database.tables", {}, None),
            ("web.search", {"query": "vira"}, None),
            ("vira.verify", {}, None),
        ]
        for name, arguments, workspace_id in scenarios:
            with self.subTest(tool=name):
                result = self._call(name, arguments, workspace_id)
                self.assertTrue(result.ok, result.error)


if __name__ == "__main__":
    unittest.main()
