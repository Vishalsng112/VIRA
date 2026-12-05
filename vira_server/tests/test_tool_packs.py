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
from vira_server.tools.packs.web import SearchTool, WebService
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
            sandbox_backend="bubblewrap",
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
        pack_ids = {manifest.pack_id for manifest in manifests}
        self.assertIn("dev", pack_ids)
        self.assertTrue(pack_ids.isdisjoint({"shell", "workspace", "sandbox"}))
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
            "knowledge.read", "vira.read", "execution.run",
            "execution.manage", "workspace.write", "external.tool",
        ):
            self.assertIn(capability, capabilities)
        effects = {
            (rule.capability, rule.effect)
            for rule in read_only_policy_rules()
        }
        self.assertIn(("execution.manage", "ask"), effects)
        self.assertIn(("workspace.write", "allow"), effects)
        self.assertIn(("execution.run", "allow"), effects)

    def test_dev_write_effect_can_be_undone(self):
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
            name="dev.write",
            arguments={"path": "note.txt", "content": "before"},
        ), context))
        self.assertTrue(first.envelope.ok)
        second = asyncio.run(self.executor.execute(ToolCall(
            call_id="write-2",
            name="dev.write",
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

    def test_dev_exec_effect_is_irreversible(self):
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
            name="dev.exec",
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

    def test_web_search_fails_closed_on_unexpected_empty_page(self):
        async def blocked_fetcher(
            url: str,
            headers: dict[str, str],
        ) -> tuple[int, str, str]:
            return 200, "<html><body>blocked</body></html>", "text/html"

        blocked = SearchTool(WebService(self.settings, blocked_fetcher))
        envelope = asyncio.run(blocked.invoke(
            {"query": "vira"},
            ToolContext(user_id=1),
        ))
        self.assertFalse(envelope.ok)
        self.assertEqual(envelope.error.code, "tool.failed")
        self.assertIn("unexpected response", envelope.error.message)

        async def no_results_fetcher(
            url: str,
            headers: dict[str, str],
        ) -> tuple[int, str, str]:
            return (
                200,
                '<div class="no-results">No results.</div>',
                "text/html",
            )

        empty = asyncio.run(
            WebService(self.settings, no_results_fetcher).search("nothing")
        )
        self.assertEqual(empty, [])

    def test_dev_tool_descriptions_are_explicit_for_models(self):
        exec_tool = self.registry.require("dev.exec")
        read_tool = self.registry.require("dev.read")
        write_tool = self.registry.require("dev.write")
        self.assertIn("persistent", exec_tool.metadata.description)
        self.assertIn("/workspace", exec_tool.metadata.description)
        self.assertIn("/workspace", read_tool.metadata.description)
        self.assertIn("/workspace", write_tool.metadata.description)
        names = set(self.registry.names())
        self.assertFalse({
            name for name in names
            if name.startswith(("workspace.", "sandbox.", "shell."))
        })

    def test_dev_environment_tools_share_workspace(self):
        workspace = self.workspaces.create(
            WorkspaceCreateRequest(user_id=1, name="Dev")
        )
        written = self._call("dev.write", {
            "path": "app.py",
            "content": "print('dev-root')",
        }, workspace.workspace_id)
        self.assertTrue(written.ok, written.error)
        executed = self._call("dev.exec", {
            "command": "pwd; python3 app.py",
        }, workspace.workspace_id)
        self.assertTrue(executed.ok, executed.error)
        self.assertIn("/workspace", executed.data["job"]["output"])
        self.assertIn("dev-root", executed.data["job"]["output"])
        read = self._call("dev.read", {"path": "app.py"}, workspace.workspace_id)
        self.assertIn("dev-root", read.data["file"]["content"])
        listed = self._call("dev.list", {}, workspace.workspace_id)
        self.assertTrue(any(
            item["path"] == "app.py" for item in listed.data["entries"]
        ))
        first = self._call("dev.exec", {"command": "pwd"}, workspace.workspace_id)
        sandbox_id = first.data["job"]["sandbox_id"]
        reset = self._call("dev.reset", {}, workspace.workspace_id)
        self.assertNotEqual(reset.data["sandbox"]["sandbox_id"], sandbox_id)
        after = self._call("dev.exec", {"command": "cat app.py"}, workspace.workspace_id)
        self.assertIn("dev-root", after.data["job"]["output"])

    def test_dev_accepts_workspace_absolute_paths(self):
        workspace = self.workspaces.create(
            WorkspaceCreateRequest(user_id=1, name="AbsolutePaths")
        )
        written = self._call("dev.write", {
            "path": "/workspace/absolute.py",
            "content": "print('absolute')",
        }, workspace.workspace_id)
        self.assertTrue(written.ok, written.error)
        read = self._call(
            "dev.read", {"path": "/workspace/absolute.py"}, workspace.workspace_id)
        self.assertIn("absolute", read.data["file"]["content"])
        listed = self._call("dev.list", {}, workspace.workspace_id)
        self.assertTrue(any(
            item["path"] == "absolute.py" for item in listed.data["entries"]
        ))

    def test_dev_snapshot_and_restore(self):
        workspace = self.workspaces.create(
            WorkspaceCreateRequest(user_id=1, name="Snapshot")
        )
        self._call("dev.write", {
            "path": "state.txt",
            "content": "original",
        }, workspace.workspace_id)
        snapshot = self._call("dev.snapshot", {
            "label": "before-change",
        }, workspace.workspace_id)
        self.assertTrue(snapshot.ok, snapshot.error)
        self._call("dev.write", {
            "path": "state.txt",
            "content": "changed",
        }, workspace.workspace_id)
        restored = self._call("dev.restore", {
            "snapshot_id": snapshot.data["snapshot"]["snapshot_id"],
        }, workspace.workspace_id)
        self.assertTrue(restored.data["restored"])
        read = self._call("dev.read", {"path": "state.txt"}, workspace.workspace_id)
        self.assertEqual(read.data["file"]["content"], "original")

    def test_dev_file_and_command_share_one_root(self):
        workspace = self.workspaces.create(
            WorkspaceCreateRequest(user_id=1, name="Unified")
        )
        written = self._call("dev.write", {
            "path": "shared.txt",
            "content": "shared-root",
        }, workspace.workspace_id)
        self.assertTrue(written.ok, written.error)
        run = self._call("dev.exec", {
            "command": "cat shared.txt",
        }, workspace.workspace_id)
        self.assertTrue(run.ok, run.error)
        self.assertIn("shared-root", run.data["job"]["output"])
        read = self._call("dev.read", {
            "path": "shared.txt",
        }, workspace.workspace_id)
        self.assertIn("shared-root", read.data["file"]["content"])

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
        self._call("dev.write", {
            "path": "notes.txt",
            "content": "aurora release notes",
        }, workspace.workspace_id)
        scenarios = [
            ("vira.context", {}, None),
            ("knowledge.search", {"text": "release codename"}, None),
            ("dev.exec", {"command": "grep -r aurora ."}, workspace.workspace_id),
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
