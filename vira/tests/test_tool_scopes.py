"""Phase 5: sandbox, MCP, knowledge and database policy scopes."""
import unittest
from pathlib import Path

import yaml
from mcp.types import Tool as MCPToolDef

from vira.security.policy import Decision, load_policy
from vira.security.policy.facts import build_request, tool_ref
from vira.agent_runtime.runtime import AgentRuntime
from vira.tooling.contract import ToolPermission
from vira.tooling.mcp_tool import MCPToolAdapter
from vira.tooling.service import ToolService
from vira.tooling.servers.database.tools import DatabaseQueryTool
from vira.tooling.servers.knowledge.tools import KnowledgeWriteTool
from vira.tooling.servers.workspace.sandbox import SandboxTool


class SandboxPolicyScopeTests(unittest.TestCase):
    def setUp(self):
        self.tool = SandboxTool(None)

    def test_write_and_execute_have_distinct_capabilities(self):
        write = build_request(
            name="workspace.sandbox", tool=self.tool, action="write",
            arguments={"operation": "write", "path": "lib/main.dart",
                       "content": "x"},
            user_id=1,
        )
        self.assertEqual(write.tool.environment, "sandbox")
        self.assertEqual(write.tool.capabilities, ("filesystem.write",))
        self.assertEqual(write.tool.resource_kind, "path")
        self.assertEqual(write.resource.value, "sandbox:/lib/main.dart")
        self.assertEqual(self.tool.policy_action({"operation": "write"}),
                         "write")

        execute = build_request(
            name="workspace.sandbox", tool=self.tool, action="execute",
            arguments={"operation": "execute", "command": ["python3", "a.py"]},
            user_id=1,
        )
        self.assertEqual(execute.tool.capabilities, ("process.execute",))
        self.assertEqual(execute.tool.resource_kind, "command")
        self.assertEqual(execute.resource.value, "command:python3")
        self.assertEqual(self.tool.policy_action({"operation": "execute"}),
                         "execute")

    def test_delete_and_install_are_high_risk(self):
        self.assertEqual(self.tool.policy_action({"operation": "delete_file"}),
                         "delete")
        self.assertEqual(
            self.tool.policy_facts({"operation": "delete_file"})["risk"],
            "high")
        install = self.tool.policy_facts({"operation": "install"})
        self.assertIn("process.execute", install["capabilities"])
        self.assertIn("network.fetch", install["capabilities"])
        self.assertEqual(install["risk"], "high")


class ExternalAndKnowledgeScopeTests(unittest.TestCase):
    def test_mcp_resource_includes_server_and_tool(self):
        tool = MCPToolAdapter(
            MCPToolDef(name="create_issue", description="", inputSchema={}),
            None, ToolPermission(actions=["execute"]), "github",
        )
        request = build_request(
            name="create_issue", tool=tool, action="execute",
            arguments={"title": "x"}, user_id=1,
        )
        self.assertEqual(request.tool.capabilities, ("external.tool",))
        self.assertEqual(request.tool.environment, "mcp")
        self.assertEqual(request.resource.kind, "mcp")
        self.assertEqual(request.resource.value, "mcp:github/create_issue")

    def test_knowledge_and_database_scopes(self):
        knowledge = build_request(
            name="knowledge.write", tool=KnowledgeWriteTool(),
            action="write", arguments={"content": "x", "scope": "personal"},
            user_id=1,
        )
        self.assertEqual(knowledge.tool.capabilities, ("knowledge.write",))
        self.assertEqual(knowledge.tool.environment, "knowledge")
        self.assertEqual(knowledge.resource.value, "knowledge:personal")

        database = build_request(
            name="database.query", tool=DatabaseQueryTool(), action="read",
            arguments={"sql": "select 1"}, user_id=1,
        )
        self.assertEqual(database.tool.capabilities, ("database.read",))
        self.assertEqual(database.tool.environment, "database")
        self.assertEqual(database.resource.value, "db:query")


class ServiceFacadeTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from vira.auth import auth, database
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old_path = database.DB_PATH
        old_url = database.DATABASE_URL
        database.DB_PATH = Path(self.tmp.name) / "tool-scopes.sqlite3"
        database.DATABASE_URL = ""
        self.addCleanup(setattr, database, "DB_PATH", old_path)
        self.addCleanup(setattr, database, "DATABASE_URL", old_url)
        database.init_db()
        auth.create_admin("scopetest", "scopetest1")

    def test_tool_service_exposes_approval_proposal(self):
        from vira.tooling.servers.workspace.tools import WriteFileTool
        service = ToolService()
        service.register_tool(WriteFileTool())
        proposal, _request = service.approval_proposal(
            "workspace.write_file", "write",
            {"path": "gym_workout_app/lib/main.dart"},
            caller_user_id=1, agent_id="profile:build",
            workspace_root="/repo",
        )
        self.assertEqual(proposal["exact"],
                         "workspace:/gym_workout_app/lib/main.dart")
        self.assertEqual(proposal["folder"],
                         "workspace:/gym_workout_app/lib/**")

    def test_runtime_uses_dynamic_action_with_supervised_service(self):
        service = ToolService()
        service.register_tool(SandboxTool(None))
        runtime = AgentRuntime(None, None, service, None)
        self.assertEqual(
            runtime.tool_preferred_action(
                "workspace.sandbox", {"operation": "write"}),
            "write",
        )
        self.assertEqual(
            runtime.tool_preferred_action(
                "workspace.sandbox", {"operation": "execute"}),
            "execute",
        )


class ScopedPolicyDecisionTests(unittest.TestCase):
    def setUp(self):
        config = yaml.safe_load(
            (Path(__file__).resolve().parents[2] / "config.yaml").read_text(
                encoding="utf-8"))
        self.engine = load_policy(config["security"]["policy"])

    def test_framework_tools_have_real_policy_facts(self):
        cases = {
            "delegate": "agent.delegate",
            "subagent": "agent.delegate",
            "question": "agent.question",
            "todo": "agent.todo",
            "skill": "skill.load",
            "tool_search": "tool.search",
        }
        for name, capability in cases.items():
            with self.subTest(tool=name):
                request = build_request(
                    name=name, tool=None, action="read", arguments={},
                    user_id=1, roles=("user",), policy="coder",
                )
                self.assertIn(capability, request.tool.capabilities)
                self.assertNotIn("unknown.tool", request.tool.capabilities)
                self.assertEqual(self.engine.decide(request).decision,
                                 Decision.allow)

    def test_shell_environment_maps_to_policy(self):
        from vira.tooling.servers.shell import ShellRunTool

        cases = (
            ("host", "host", Decision.ask),
            ("project", "host_project", Decision.ask),
            ("sandbox", "sandbox", Decision.allow),
        )
        for environment, expected_environment, expected in cases:
            with self.subTest(environment=environment):
                request = build_request(
                    name="shell.run", tool=ShellRunTool(), action="execute",
                    arguments={"command": ["flutter", "analyze"],
                               "environment": environment},
                    user_id=1, roles=("user",), policy="coder",
                )
                self.assertEqual(request.tool.environment,
                                 expected_environment)
                self.assertEqual(self.engine.decide(request).decision,
                                 expected)

    def test_chat_policy_allows_new_resource_scopes(self):
        from vira.tooling.servers.vira_core.tools import ViraContextTool
        context = build_request(
            name="vira.context", tool=ViraContextTool(), action="read",
            arguments={"device_id": "phone-1"}, user_id=1, roles=("user",),
            policy="chat",
        )
        self.assertEqual(self.engine.decide(context).decision, Decision.allow)

        mcp = MCPToolAdapter(
            MCPToolDef(name="create_issue", description="", inputSchema={}),
            None, ToolPermission(actions=["execute"]), "github",
        )
        external = build_request(
            name="create_issue", tool=mcp, action="execute",
            arguments={}, user_id=1, roles=("user",), policy="chat",
        )
        self.assertEqual(self.engine.decide(external).decision, Decision.allow)

        database = build_request(
            name="database.query", tool=DatabaseQueryTool(), action="read",
            arguments={"sql": "select 1"}, user_id=1, roles=("user",),
            policy="chat",
        )
        self.assertEqual(self.engine.decide(database).decision, Decision.allow)



if __name__ == "__main__":
    unittest.main()
