"""Policy engine, facts, explain output and executor cut-over."""
import asyncio
import tempfile
import unittest
from pathlib import Path

import yaml

from vira.security.policy import (
    Decision,
    PolicyEngine,
    PolicySet,
    Rule,
    build_request,
    explain,
    load_policy,
    tool_facts,
)
from vira.tools import StrictModel, ToolContext, BaseTool, ToolPermission
from vira.tools.core.executor import ToolExecutor
from vira.tools.core.registry import ToolRegistry
from vira.tools.packs.shell.tools import ShellRunTool
from vira.tools.packs.workspace.tools import ReadFileTool, WriteFileTool


class _AllowAll:
    def authorize(self, permission: str) -> bool:
        return True


class _EchoInput(StrictModel):
    text: str = ""


class _EchoOutput(StrictModel):
    text: str


class _EchoTool(BaseTool):
    namespace = "test"
    name = "echo"
    title = "Echo"
    description = "Echo text."
    when_to_use = "Tests."
    category = "test"
    capabilities = ("test.echo",)
    permissions = ToolPermission(actions=["read"])
    input_model = _EchoInput
    output_model = _EchoOutput

    async def run(self, params: _EchoInput, context: ToolContext) -> _EchoOutput:
        assert context.agent_id == "agent-1"
        return _EchoOutput(text=params.text)


class LoaderTests(unittest.TestCase):
    def test_last_match_wins_and_default_applies(self):
        engine = load_policy({
            "default": "allow",
            "policies": {"chat": {"rules": [
                {"id": "allow-runtime", "match": {"tool": "shell.run"},
                 "effect": "allow"},
                {"id": "deny-runtime", "match": {"tool": "shell.run"},
                 "effect": "deny"},
            ]}},
        })
        request = build_request(
            name="shell.run", tool=ShellRunTool, action="execute",
            arguments={"command": ["date"], "environment": "host"}, user_id=1,
            roles=("admin",), policy="chat")
        self.assertEqual(engine.decide(request).decision, Decision.deny)
        other = build_request(
            name="workspace.write_file", tool=WriteFileTool, action="write",
            arguments={"path": "a"}, user_id=1, roles=("admin",), policy="chat")
        self.assertEqual(engine.decide(other).decision, Decision.allow)

    def test_unknown_match_field_is_a_config_error(self):
        with self.assertRaises(ValueError):
            load_policy({"policies": {"chat": {"rules": [
                {"id": "bad", "match": {"nonsense": "x"}, "effect": "allow"},
            ]}}})

    def test_missing_policy_denies(self):
        engine = PolicyEngine({"chat": PolicySet("chat")}, "chat")
        request = build_request(
            name="shell.run", tool=ShellRunTool, action="execute",
            arguments={"command": ["date"], "environment": "host"}, user_id=1, policy="other")
        self.assertEqual(engine.decide(request).decision, Decision.deny)

    def test_role_grant_cannot_exceed_or_be_exceeded(self):
        engine = load_policy({
            "default": "deny",
            "roles": {"user": {"grants": ["filesystem.read"]}},
            "policies": {"chat": {
                "grants": ["filesystem.read", "filesystem.write"],
                "rules": [
                    {"id": "allow-read",
                     "match": {"capability": "filesystem.read"},
                     "effect": "allow"},
                    {"id": "allow-write",
                     "match": {"capability": "filesystem.write"},
                     "effect": "allow"},
                ],
            }},
        })
        read = build_request(
            name="workspace.read_file", tool=ReadFileTool, action="read",
            arguments={"path": "a"}, user_id=1, roles=("user",), policy="chat")
        write = build_request(
            name="workspace.write_file", tool=WriteFileTool, action="write",
            arguments={"path": "a"}, user_id=1, roles=("user",), policy="chat")
        self.assertEqual(engine.decide(read).decision, Decision.allow)
        self.assertEqual(engine.decide(write).decision, Decision.deny)

    def test_plan_policy_is_read_only(self):
        config = yaml.safe_load(
            (Path(__file__).resolve().parents[3] / "config.yaml").read_text(
                encoding="utf-8"))
        engine = load_policy(config["security"]["policy"])
        read = build_request(
            name="workspace.read_file", tool=ReadFileTool, action="read",
            arguments={"path": "a"}, user_id=1, roles=("user",), policy="plan")
        write = build_request(
            name="workspace.write_file", tool=WriteFileTool, action="write",
            arguments={"path": "a", "content": "x"}, user_id=1,
            roles=("user",), policy="plan")
        run = build_request(
            name="shell.run", tool=ShellRunTool, action="execute",
            arguments={"command": ["date"], "environment": "host"},
            user_id=1, roles=("user",), policy="plan")
        self.assertEqual(engine.decide(read).decision, Decision.allow)
        self.assertEqual(engine.decide(write).decision, Decision.deny)
        # Plan is read-only: command execution is denied.
        self.assertEqual(engine.decide(run).decision, Decision.deny)

    def test_default_deny_when_no_rule_matches(self):
        engine = load_policy({
            "default": "deny",
            "roles": {"user": {"grants": ["*"]}},
            "policies": {"chat": {"grants": ["*"]}},
        })
        request = build_request(
            name="shell.run", tool=ShellRunTool, action="execute",
            arguments={"command": ["date"], "environment": "host"}, user_id=1, roles=("user",),
            policy="chat")
        self.assertEqual(engine.decide(request).decision, Decision.deny)

    def test_unknown_tool_is_denied_by_default(self):
        engine = load_policy({
            "default": "deny",
            "roles": {"user": {"grants": ["external.tool"]}},
            "policies": {"chat": {
                "grants": ["external.tool"],
                "rules": [{"id": "allow-external",
                           "match": {"capability": "external.tool"},
                           "effect": "allow"}],
            }},
        })
        unknown = build_request(
            name="mystery.tool", tool=None, action="read", arguments={},
            user_id=1, roles=("user",), policy="chat")
        mcp = build_request(
            name="mcp_server.database_query", tool=None, action="read",
            arguments={}, user_id=1, roles=("user",), policy="chat")
        self.assertEqual(engine.decide(unknown).decision, Decision.deny)
        self.assertEqual(engine.decide(mcp).decision, Decision.allow)

    def test_resource_scope_is_a_hard_boundary(self):
        engine = load_policy({
            "default": "allow",
            "roles": {"user": {"grants": ["*"]}},
            "policies": {"chat": {
                "grants": ["*"],
                "scope": ["workspace:/**", "sandbox:/**", "command:*",
                          "url:**"],
                "rules": [{"id": "allow-all", "match": {"tool": "*"},
                           "effect": "allow"}],
            }},
        })
        inside = build_request(
            name="workspace.read_file", tool=ReadFileTool, action="read",
            arguments={"path": "src/a.py"}, user_id=1, roles=("user",),
            policy="chat", workspace_root="/tmp/work")
        outside = build_request(
            name="workspace.read_file", tool=ReadFileTool, action="read",
            arguments={"path": "../../etc/passwd"}, user_id=1, roles=("user",),
            policy="chat", workspace_root="/tmp/work")
        sandbox = build_request(
            name="shell.run", tool=ShellRunTool, action="execute",
            arguments={"command": ["true"], "environment": "sandbox"},
            user_id=1, roles=("user",), policy="chat", workspace_root="/tmp/work")
        self.assertEqual(engine.decide(inside).decision, Decision.allow)
        self.assertEqual(engine.decide(outside).decision, Decision.deny)
        self.assertEqual(engine.decide(sandbox).decision, Decision.allow)


class FactTests(unittest.TestCase):
    def test_shell_environment_and_resource(self):
        capabilities, environment, kind, risk = tool_facts(
            "shell.run", ShellRunTool, {"environment": "sandbox"})
        self.assertIn("process.execute", capabilities)
        self.assertEqual(environment, "sandbox")
        self.assertEqual(kind, "command")
        self.assertEqual(risk, "high")
        request = build_request(
            name="shell.run", tool=ShellRunTool, action="execute",
            arguments={"command": ["true"], "environment": "sandbox"},
            user_id=1, workspace_root="/tmp")
        self.assertEqual(request.resource.value, "command:true")
        self.assertEqual(request.tool.resource_kind, "command")

    def test_command_class_is_part_of_the_request(self):
        request = build_request(
            name="shell.run", tool=ShellRunTool, action="execute",
            arguments={"command": ["cat", "x"], "environment": "host"},
            user_id=1, workspace_root="/tmp")
        self.assertEqual(request.command_class, "sensitive_read")
        self.assertEqual(request.resource.value, "command:cat")


class ExplainTests(unittest.TestCase):
    def test_explain_contains_decision_and_rule(self):
        engine = load_policy({})
        request = build_request(
            name="workspace.write_file", tool=WriteFileTool, action="write",
            arguments={"path": "src/a.py", "content": "x"}, user_id=1,
            roles=("admin",), policy="chat", workspace_root="/tmp")
        decision = engine.decide(request)
        text = explain(decision, request)
        self.assertIn("Decision: ask", text)
        self.assertIn("Rule: chat/workspace-write-approval", text)
        self.assertIn("workspace:/src/a.py", text)


class ExecutorPolicyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        from vira.identity.auth import auth, database
        old_path = database.DB_PATH
        old_url = database.DATABASE_URL
        database.DB_PATH = Path(self.tmp.name) / "policy.sqlite3"
        database.DATABASE_URL = ""
        self.addCleanup(setattr, database, "DB_PATH", old_path)
        self.addCleanup(setattr, database, "DATABASE_URL", old_url)
        database.init_db()
        auth.create_admin("policyuser", "policypass1")
        import vira.tools.core.context as tool_context
        self.token = tool_context.workspace.set(self.tmp.name)
        self.addCleanup(tool_context.workspace.reset, self.token)

    def executor(self, registry, policy):
        return ToolExecutor(
            registry, approval_config={"enabled": True},
            policy_config=policy)

    async def test_policy_deny_blocks_execution(self):
        registry = ToolRegistry([ShellRunTool()])
        executor = self.executor(registry, {
            "default": "allow",
            "policies": {"chat": {"rules": [
                {"id": "deny-runtime", "match": {"tool": "shell.run"},
                 "effect": "deny"},
            ]}},
        })
        result = await executor.execute(
            "shell.run", agent_id="agent-1", caller_user_id=1,
            command=["date"], environment="host")
        self.assertTrue(result.is_error)
        self.assertIn("POLICY_DENIED", result.content[0].text)

    async def test_workspace_write_asks(self):
        registry = ToolRegistry([WriteFileTool()])
        executor = self.executor(registry, {
            "default": "allow",
            "policies": {"chat": {"rules": [
                {"id": "write-ask",
                 "match": {"capability": "filesystem.write"},
                 "effect": "ask"},
            ]}},
        })
        result = await executor.execute(
            "workspace.write_file", agent_id="agent-1", caller_user_id=1,
            path="note.txt", content="x")
        self.assertTrue(result.is_error)
        self.assertIn("APPROVAL_REQUIRED", result.content[0].text)

    async def test_base_tool_identity_is_context_not_kwargs(self):
        registry = ToolRegistry([_EchoTool()])
        executor = self.executor(registry, {"default": "allow"})
        result = await executor.execute(
            "test.echo", agent_id="agent-1", caller_user_id=1, text="hi")
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertIn('"text":"hi"', result.content[0].text)


if __name__ == "__main__":
    unittest.main()
