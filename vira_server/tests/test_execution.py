"""Workspace, sandbox and object storage tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.core.contracts import ValidationError
from vira_server.execution.contracts import WorkspaceCreateRequest
from vira_server.execution.service import LocalStorage, SandboxService, WorkspaceService
from vira_server.execution.store import ExecutionStore
from vira_server.platform.settings import ServerSettings


class ExecutionServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = ServerSettings(
            data_dir=self.root / "data",
            workspace_root=self.root / "workspaces",
            storage_root=self.root / "storage",
        )
        apply_migrations(self.settings)
        database = database_from_settings(self.settings)
        registry = build_ownership_registry()
        self.store = ExecutionStore(database, registry)
        self.workspaces = WorkspaceService(self.store, self.settings)
        self.sandboxes = SandboxService(self.store, self.workspaces)
        self.storage = LocalStorage(self.store, self.settings)

    def tearDown(self):
        self.tmp.cleanup()

    def test_workspace_lifecycle_and_path_validation(self):
        workspace = self.workspaces.create(WorkspaceCreateRequest(user_id=1, name="Project"))
        self.assertTrue(Path(workspace.root).is_dir())
        self.assertEqual(self.workspaces.get(workspace.workspace_id, 1).name, "Project")
        self.assertEqual(len(self.workspaces.list_for_user(1)), 1)
        with self.assertRaises(ValidationError):
            self.workspaces.resolve(workspace.workspace_id, 1, "../escape")

    def test_sandbox_run_and_stop(self):
        workspace = self.workspaces.create(WorkspaceCreateRequest(user_id=1, name="Project"))
        sandbox = self.sandboxes.create(workspace.workspace_id, 1)
        job = __import__("asyncio").run(self.sandboxes.run(
            sandbox.sandbox_id, "echo hello", 1
        ))
        self.assertEqual(job.status.value, "succeeded")
        self.assertIn("hello", job.output)
        self.assertTrue(self.sandboxes.stop(sandbox.sandbox_id, 1))

    def test_local_storage(self):
        obj = self.storage.put("notes.txt", b"hello", "text/plain", 1)
        self.assertEqual(self.storage.read(obj.object_id, 1), b"hello")
        self.assertEqual(len(self.storage.list_objects(1)), 1)
        self.assertTrue(self.storage.delete(obj.object_id, 1))
        self.assertFalse(self.storage.delete(obj.object_id, 1))


class ExecutionApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = ServerSettings(
            data_dir=self.root / "data",
            workspace_root=self.root / "workspaces",
            storage_root=self.root / "storage",
        )
        self.client_context = TestClient(create_app(self.settings))
        self.client = self.client_context.__enter__()
        self.client.post("/api/v1/auth/setup", json={
            "username": "admin", "password": "password123",
        })
        self.client.post("/api/v1/auth/login", json={
            "username": "admin", "password": "password123",
        })

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_workspace_sandbox_and_storage(self):
        workspace = self.client.post("/api/v1/workspaces", json={"name": "Project"})
        self.assertEqual(workspace.status_code, 200)
        workspace_id = workspace.json()["workspace_id"]
        sandbox = self.client.post(f"/api/v1/workspaces/{workspace_id}/sandboxes")
        self.assertEqual(sandbox.status_code, 200)
        sandbox_id = sandbox.json()["sandbox_id"]
        job = self.client.post(f"/api/v1/sandboxes/{sandbox_id}/run", json={
            "command": "echo hello",
        })
        self.assertEqual(job.status_code, 200)
        self.assertIn("hello", job.json()["output"])
        stored = self.client.post("/api/v1/storage/objects", json={
            "key": "notes.txt",
            "content": "hello",
            "content_type": "text/plain",
        })
        self.assertEqual(stored.status_code, 200)
        object_id = stored.json()["object_id"]
        read = self.client.get(f"/api/v1/storage/objects/{object_id}")
        self.assertEqual(read.status_code, 200)
        self.assertEqual(read.content, b"hello")
        deleted = self.client.delete(f"/api/v1/storage/objects/{object_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.json()["deleted"])


if __name__ == "__main__":
    unittest.main()
