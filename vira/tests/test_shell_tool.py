"""Unified shell tool contract."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from vira.tooling import ToolContext
from vira.tooling.servers.shell.tools import (
    ShellJobTool,
    ShellRunTool,
)


class FakeSandboxManager:
    supports_user_ownership = True

    def __init__(self):
        self.calls = []

    async def find_or_create(self, agent_id, user_id=None, **kwargs):
        return {"sandbox_id": "sandbox-1"}

    async def get(self, sandbox_id, agent_id, user_id=None):
        return {"sandbox_id": sandbox_id}

    async def execute(self, sandbox_id, command, agent_id,
                      timeout_seconds=None, **kwargs):
        self.calls.append(("execute", command, kwargs))
        return {
            "exit_code": 0,
            "stdout": "sandbox-ok",
            "stderr": "",
            "truncated": False,
            "duration_ms": 3,
        }

    async def start(self, sandbox_id, command, agent_id, **kwargs):
        self.calls.append(("start", command, kwargs))
        return {"job_id": "sandbox-job", "status": "running"}

    async def job(self, job_id, agent_id, user_id=None):
        return {
            "job_id": job_id,
            "status": "completed",
            "exit_code": 0,
            "stdout": "done",
            "stderr": "",
            "truncated": False,
            "command": "tool test",
        }

    async def job_logs(self, job_id, agent_id, user_id=None):
        return await self.job(job_id, agent_id, user_id)


class ShellRunTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def context(self):
        return ToolContext(agent_id="agent-1", user_id=1,
                           workspace_root=str(self.root))

    async def test_host_command_with_argv(self):
        result = await ShellRunTool().invoke(
            {"command": ["python3", "-c", "print('host-ok')"],
             "environment": "host"}, self.context())
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.data.exit_code, 0)
        self.assertEqual(result.data.environment, "host")
        self.assertIn("host-ok", result.data.stdout)
        self.assertTrue(result.data.output_ref)

    async def test_project_command_with_shell_pipeline(self):
        result = await ShellRunTool().invoke(
            {"command": "printf 'a\\nb\\n' | wc -l",
             "environment": "project"}, self.context())
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.data.exit_code, 0)
        self.assertEqual(result.data.environment, "project")
        self.assertEqual(result.data.stdout.strip(), "2")

    async def test_nonzero_exit_is_an_observation(self):
        result = await ShellRunTool().invoke(
            {"command": ["python3", "-c", "import sys; sys.exit(7)"],
             "environment": "host"}, self.context())
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.data.exit_code, 7)
        self.assertEqual(result.data.status, "failed")
        self.assertTrue(result.data.next_steps)

    async def test_workdir_escape_is_rejected(self):
        result = await ShellRunTool().invoke(
            {"command": ["pwd"], "environment": "host", "workdir": "../"},
            self.context())
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, "workdir_escape")

    async def test_background_job_can_be_inspected(self):
        result = await ShellRunTool().invoke(
            {"command": ["python3", "-c",
                         "import time; time.sleep(0.2); print('done')"],
             "environment": "host", "background": True}, self.context())
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.data.status, "running")
        self.assertTrue(result.data.job_id)
        await asyncio.sleep(0.6)
        job = await ShellJobTool().invoke(
            {"job_id": result.data.job_id, "action": "logs"}, self.context())
        self.assertTrue(job.ok, job.error)
        self.assertEqual(job.data.status, "completed")
        self.assertEqual(job.data.exit_code, 0)
        self.assertIn("done", job.data.stdout)

    async def test_sandbox_environment_uses_the_sandbox_manager(self):
        manager = FakeSandboxManager()
        result = await ShellRunTool(manager=manager).invoke(
            {"command": ["tool", "test"], "environment": "sandbox"},
            self.context())
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.data.environment, "sandbox")
        self.assertEqual(result.data.sandbox_id, "sandbox-1")
        self.assertEqual(result.data.stdout, "sandbox-ok")
        self.assertEqual(manager.calls[0][0], "execute")

    async def test_sandbox_background_returns_a_job(self):
        manager = FakeSandboxManager()
        result = await ShellRunTool(manager=manager).invoke(
            {"command": ["tool", "test"], "environment": "sandbox",
             "background": True}, self.context())
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.data.job_id, "sandbox-job")
        self.assertEqual(manager.calls[0][0], "start")
        job = await ShellJobTool(manager=manager).invoke(
            {"job_id": "sandbox-job", "action": "status"}, self.context())
        self.assertTrue(job.ok, job.error)
        self.assertEqual(job.data.environment, "sandbox")
        self.assertEqual(job.data.status, "completed")


if __name__ == "__main__":
    unittest.main()
