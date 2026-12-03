"""Narrow sandbox file tools replace workspace.sandbox operations."""
import unittest

from vira.tooling import ToolContext
from vira.tooling.servers.workspace.sandbox import SandboxTool
from vira.tooling.servers.sandbox.tools import (
    SandboxDeleteTool,
    SandboxDestroyTool,
    SandboxInfoTool,
    SandboxInstallTool,
    SandboxListTool,
    SandboxReadTool,
    SandboxSearchTool,
    SandboxWriteTool,
)


class FakeSandboxManager:
    supports_user_ownership = True

    def __init__(self):
        self.files = {}
        self.deleted = []
        self.installed = []

    async def find_or_create(self, agent_id, user_id=None, **kwargs):
        return {"sandbox_id": "sbx-1", "workspace": "/tmp/sandbox"}

    async def get(self, sandbox_id, agent_id, user_id=None):
        return {"sandbox_id": sandbox_id, "status": "idle",
                "workspace": "/tmp/sandbox", "policy": {}}

    async def usage(self, sandbox_id, agent_id, user_id=None):
        return {"bytes": 12, "files": 1}

    async def write_file(self, sandbox_id, agent_id, path, content="",
                         append=False, user_id=None):
        self.files[path] = str(content)
        return {"path": path, "bytes": len(str(content)), "appended": append}

    async def write_files(self, sandbox_id, agent_id, files, user_id=None):
        for path, content in files.items():
            self.files[path] = str(content)
        return {"files": list(files), "count": len(files)}

    async def read_file(self, sandbox_id, agent_id, path, offset=0,
                        limit=None, user_id=None):
        content = self.files[path]
        return {"path": path, "content": content[offset:],
                "offset": offset, "size": len(content), "truncated": False}

    async def list_files(self, sandbox_id, agent_id, path="", *,
                         recursive=True, max_results=500, user_id=None):
        return {"path": path,
                "entries": [{"path": key, "type": "file"}
                            for key in sorted(self.files)]}

    async def search_files(self, sandbox_id, agent_id, pattern, path="",
                           glob="*", case_sensitive=False,
                           max_results=100, user_id=None):
        return {"pattern": pattern, "matches": [
            {"path": key, "line": 1, "preview": value}
            for key, value in self.files.items() if pattern in value]}

    async def stat_file(self, sandbox_id, agent_id, path, user_id=None):
        return {"path": path, "size": len(self.files.get(path, "")),
                "type": "file"}

    async def delete_path(self, sandbox_id, agent_id, path,
                          recursive=False, user_id=None):
        self.files.pop(path, None)
        self.deleted.append(path)
        return {"deleted": True, "path": path, "recursive": recursive}

    async def install(self, sandbox_id, packages, agent_id, manager="auto",
                      user_id=None):
        self.installed.extend(packages)
        return {"exit_code": 0, "stdout": "installed", "stderr": ""}

    async def list(self, agent_id, user_id=None):
        return {"sandboxes": [{"sandbox_id": "sbx-1"}], "count": 1}

    async def delete(self, sandbox_id, agent_id, user_id=None):
        self.deleted.append(sandbox_id)


class SandboxFileToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.manager = FakeSandboxManager()
        self.context = ToolContext(
            agent_id="agent-1", user_id=1, workspace_root="/tmp/workspace")

    async def test_write_and_read(self):
        write = await SandboxWriteTool(self.manager).invoke(
            {"path": "src/main.py", "content": "print('ok')"}, self.context)
        self.assertTrue(write.ok, write.error)
        self.assertEqual(write.data.payload["sandbox_id"], "sbx-1")

        read = await SandboxReadTool(self.manager).invoke(
            {"path": "src/main.py"}, self.context)
        self.assertTrue(read.ok, read.error)
        self.assertEqual(read.data.payload["content"], "print('ok')")

    async def test_list_search_delete_and_install(self):
        await SandboxWriteTool(self.manager).invoke(
            {"path": "a.txt", "content": "alpha"}, self.context)
        await SandboxWriteTool(self.manager).invoke(
            {"path": "b.txt", "content": "beta"}, self.context)

        listed = await SandboxListTool(self.manager).invoke({}, self.context)
        self.assertTrue(listed.ok, listed.error)
        self.assertEqual(len(listed.data.payload["entries"]), 2)

        found = await SandboxSearchTool(self.manager).invoke(
            {"pattern": "alpha"}, self.context)
        self.assertTrue(found.ok, found.error)
        self.assertEqual(len(found.data.payload["matches"]), 1)

        deleted = await SandboxDeleteTool(self.manager).invoke(
            {"path": "a.txt"}, self.context)
        self.assertTrue(deleted.ok, deleted.error)
        self.assertEqual(self.manager.deleted, ["a.txt"])

        installed = await SandboxInstallTool(self.manager).invoke(
            {"packages": ["pandas"]}, self.context)
        self.assertTrue(installed.ok, installed.error)
        self.assertEqual(self.manager.installed, ["pandas"])

    async def test_info_reports_sandbox_metadata(self):
        info = await SandboxInfoTool(self.manager).invoke({}, self.context)
        self.assertTrue(info.ok, info.error)
        self.assertEqual(info.data.payload["sandbox_id"], "sbx-1")

    async def test_destroy_uses_the_current_sandbox(self):
        destroyed = await SandboxDestroyTool(self.manager).invoke(
            {}, self.context)
        self.assertTrue(destroyed.ok, destroyed.error)
        self.assertIn("sbx-1", self.manager.deleted)


if __name__ == "__main__":
    unittest.main()


class SandboxContractTests(unittest.IsolatedAsyncioTestCase):
    def test_operation_is_inferred_from_arguments(self):
        self.assertEqual(SandboxTool._operation({"command": ["date"]}),
                         "execute")
        self.assertEqual(SandboxTool._operation(
            {"path": "a", "content": "x"}), "write")
        self.assertEqual(SandboxTool._operation({"path": "a"}), "list")
        self.assertEqual(SandboxTool._operation(
            {"command": ["date"], "operation": "run_command"}), "execute")

    async def test_host_project_paths_are_rejected(self):
        result = await SandboxTool(None).invoke(
            {"operation": "read", "path": "/repo/app/lib/main.dart"},
            ToolContext(agent_id="agent-1", workspace_root="/repo"),
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.error.code, "host_path_not_mounted")
        self.assertIn("shell.run", " ".join(result.error.next_steps))

    def test_missing_host_toolchain_points_to_shell_run(self):
        steps = SandboxTool._execution_next_steps({
            "exit_code": 127,
            "stderr": "bwrap: execvp flutter: No such file or directory",
        })
        self.assertTrue(steps)
        self.assertIn("shell.run", " ".join(steps))
        self.assertEqual(
            SandboxTool._execution_next_steps({"exit_code": 0}), [])
