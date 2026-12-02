"""Command risk classification and runtime/approval integration."""
import tempfile
import unittest
from pathlib import Path

from vira.security.command_policy import classify_command
from vira.security.policy import build_request, load_policy
from vira.tooling import ToolContext
from vira.tooling.servers.runtime.tools import RuntimeRunTool
from vira.tooling.servers.workspace.sandbox import SandboxTool
from vira.tooling.servers.workspace.tools import ReadFileTool, WriteFileTool


class ClassificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "src").mkdir()

    def risk(self, command, **kwargs):
        return classify_command(
            command, cwd=str(self.root), workspace_root=str(self.root), **kwargs)

    def test_safe_read_commands(self):
        for command in ("date", "pwd", "whoami", "id", "uname", "uptime", "df",
                        "free", "date -u", "date +%Z"):
            self.assertEqual(self.risk(command).level, "safe_read", command)

    def test_workspace_paths_are_scoped(self):
        self.assertEqual(self.risk("ls src").level, "workspace_read")
        self.assertEqual(self.risk("stat src").level, "workspace_read")
        self.assertEqual(self.risk("ls /etc").level, "sensitive_read")
        self.assertEqual(self.risk("ls ../").level, "sensitive_read")

    def test_sensitive_reads(self):
        for command in ("cat README.md", "head -n 3 README.md", "env",
                        "du -sh .", "git log", "git show HEAD"):
            self.assertEqual(self.risk(command).level, "sensitive_read", command)

    def test_git_read_only_subcommands(self):
        self.assertEqual(self.risk("git status").level, "safe_read")
        self.assertEqual(self.risk("git branch").level, "safe_read")
        self.assertEqual(self.risk("git push").level, "blocked")
        self.assertEqual(self.risk("git reset --hard").level, "blocked")

    def test_shell_and_writes_are_blocked(self):
        for command in ("rm -rf /", "date; rm -rf /", "echo $(whoami)",
                        "cat file > out", "python script.py", "curl example.com"):
            self.assertEqual(self.risk(command).level, "blocked", command)

    def test_ps_environment_flags_are_sensitive(self):
        self.assertEqual(self.risk("ps").level, "safe_read")
        self.assertEqual(self.risk("ps aux").level, "sensitive_read")
        self.assertEqual(self.risk("ps e").level, "sensitive_read")

    def test_config_can_adjust_approval_classes(self):
        self.assertEqual(
            self.risk("date", config={"safe": []}).level, "blocked")
        self.assertEqual(
            self.risk("git status", config={"sensitive": ["git"]}).level,
            "safe_read")  # git subcommand rules remain authoritative


class PolicyIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.engine = load_policy({})

    def decide(self, name, tool, action, arguments):
        request = build_request(
            name=name, tool=tool, action=action, arguments=arguments,
            user_id=1, roles=("admin",), workspace_root=str(self.root))
        return self.engine.decide(request)

    def test_safe_commands_do_not_ask(self):
        for command in (["date"], ["pwd"], ["whoami"], ["git", "status"]):
            decision = self.decide(
                "runtime.run", RuntimeRunTool, "execute", {"command": command})
            self.assertEqual(decision.decision.value, "allow", command)

    def test_sensitive_commands_ask(self):
        for command in (["cat", "x"], ["env"], ["git", "show"],
                        ["ls", "/etc"]):
            decision = self.decide(
                "runtime.run", RuntimeRunTool, "execute", {"command": command})
            self.assertEqual(decision.decision.value, "ask", command)

    def test_blocked_commands_are_denied(self):
        decision = self.decide(
            "runtime.run", RuntimeRunTool, "execute",
            {"command": ["rm", "-rf", "/"]})
        self.assertEqual(decision.decision.value, "deny")

    def test_workspace_write_asks_and_sandbox_allows(self):
        write = self.decide(
            "workspace.write_file", WriteFileTool, "write",
            {"path": "src/a.py", "content": "x"})
        self.assertEqual(write.decision.value, "ask")
        read = self.decide(
            "workspace.read_file", ReadFileTool, "read", {"path": "src/a.py"})
        self.assertEqual(read.decision.value, "allow")
        sandbox = self.decide(
            "workspace.sandbox", SandboxTool, "execute",
            {"operation": "execute", "command": ["true"]})
        self.assertEqual(sandbox.decision.value, "allow")


class RuntimeToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_date_runs_and_risk_is_reported(self):
        result = await RuntimeRunTool().invoke({"command": ["date"]}, ToolContext())
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.data.risk, "safe_read")
        self.assertTrue(result.data.stdout.strip())

    async def test_blocked_command_is_rejected(self):
        result = await RuntimeRunTool().invoke(
            {"command": ["rm", "-rf", "/"]}, ToolContext())
        self.assertFalse(result.ok)
        self.assertIn(result.error.code, {"command_not_allowed", "command_blocked"})

    async def test_shell_operator_is_rejected(self):
        result = await RuntimeRunTool().invoke(
            {"command": "date; rm -rf /"}, ToolContext())
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, "unsafe_command")


if __name__ == "__main__":
    unittest.main()
