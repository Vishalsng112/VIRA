"""Execution parity tests for sandbox isolation, files, grants and storage."""

from __future__ import annotations

import asyncio
import base64
import os
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.core.contracts import ForbiddenError, NotFoundError, UnavailableError, ValidationError
from vira_server.execution.contracts import WorkspaceCreateRequest
from vira_server.execution.service import LocalStorage, SandboxService, WorkspaceService
from vira_server.execution.store import ExecutionStore
from vira_server.platform.settings import ServerSettings


def _settings(root: Path, **overrides) -> ServerSettings:
    values = {
        "data_dir": root / "data",
        "workspace_root": root / "workspaces",
        "storage_root": root / "storage",
    }
    values.update(overrides)
    return ServerSettings(**values)


class ExecutionParityServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = _settings(self.root)
        apply_migrations(self.settings)
        database = database_from_settings(self.settings)
        registry = build_ownership_registry()
        self.store = ExecutionStore(database, registry)
        self.workspaces = WorkspaceService(self.store, self.settings)
        self.sandboxes = SandboxService(self.store, self.workspaces, self.settings)
        self.storage = LocalStorage(self.store, self.settings)

    def tearDown(self):
        self.tmp.cleanup()

    def _workspace(self, user_id: int = 1):
        return self.workspaces.create(
            WorkspaceCreateRequest(user_id=user_id, name="Project")
        )

    def _sandbox(self, user_id: int = 1):
        workspace = self._workspace(user_id)
        return workspace, self.sandboxes.create(workspace.workspace_id, user_id)

    def test_bubblewrap_isolates_filesystem(self):
        workspace, sandbox = self._sandbox()
        self.assertTrue(Path(sandbox.sandbox_id))
        job = asyncio.run(self.sandboxes.run(
            sandbox.sandbox_id,
            "pwd; echo inside > inside.txt; cat inside.txt",
            1,
        ))
        self.assertEqual(job.status.value, "succeeded", job.output)
        self.assertIn("/workspace", job.output)
        self.assertIn("inside", job.output)
        self.assertTrue((Path(workspace.root) / "inside.txt").is_file())
        escaped = asyncio.run(self.sandboxes.run(
            sandbox.sandbox_id,
            "touch /etc/vira-sandbox-escape || true; test -e /etc/vira-sandbox-escape && exit 9 || exit 0",
            1,
        ))
        self.assertEqual(escaped.status.value, "succeeded", escaped.output)
        self.assertFalse(Path("/etc/vira-sandbox-escape").exists())

    def test_idle_environments_are_stopped(self):
        workspace, sandbox = self._sandbox()
        self.assertEqual(self.sandboxes.stop_idle(0), 1)
        row = self.store.get_sandbox(sandbox.sandbox_id, 1)
        self.assertEqual(row["status"], "stopped")

    def test_timeout_output_limit_and_cancellation(self):
        workspace = self._workspace()
        limited = SandboxService(
            self.store,
            self.workspaces,
            _settings(
                self.root,
                sandbox_timeout_seconds=1,
                sandbox_max_output_bytes=1024,
            ),
        )
        sandbox = limited.create(workspace.workspace_id, 1)
        started = time.monotonic()
        timed_out = asyncio.run(limited.run(
            sandbox.sandbox_id, "sleep 5", 1
        ))
        self.assertEqual(timed_out.status.value, "failed")
        self.assertIn("timed out", timed_out.output)
        self.assertLess(time.monotonic() - started, 4)
        truncated = asyncio.run(limited.run(
            sandbox.sandbox_id,
            "python3 -c \"print('x' * 5000)\"",
            1,
        ))
        self.assertTrue(truncated.truncated)
        self.assertLessEqual(len(truncated.output), 1100)

        async def cancel_flow():
            job = await limited.start(sandbox.sandbox_id, "sleep 10", 1)
            await asyncio.sleep(0.3)
            self.assertTrue(await limited.cancel(job.job_id, 1))
            await asyncio.sleep(0.3)
            return limited.job(job.job_id, 1)

        cancelled = asyncio.run(cancel_flow())
        self.assertEqual(cancelled.status.value, "cancelled")

    def test_streaming_output(self):
        _, sandbox = self._sandbox()

        async def collect():
            job = await self.sandboxes.start(
                sandbox.sandbox_id,
                "printf 'alpha'; sleep 0.2; printf 'beta'",
                1,
            )
            chunks = []
            async for chunk in self.sandboxes.stream(job.job_id, 1):
                chunks.append(chunk)
            return "".join(chunks), self.sandboxes.job(job.job_id, 1)

        output, job = asyncio.run(collect())
        self.assertEqual(job.status.value, "succeeded")
        self.assertIn("alpha", output)
        self.assertIn("beta", output)

    def test_workspace_usage_reporting(self):
        workspace = self._workspace()
        self.workspaces.write_file(workspace.workspace_id, 1, "src/a.txt", "hello")
        usage = self.workspaces.usage(workspace.workspace_id, 1)
        self.assertEqual(usage.files, 1)
        self.assertEqual(usage.bytes, 5)
        self.assertGreater(usage.quota, 0)

    def test_workspace_files_search_and_symlink_escape(self):
        workspace = self._workspace()
        written = self.workspaces.write_file(
            workspace.workspace_id, 1, "src/main.py", "print('hello')\n"
        )
        self.assertEqual(written.size, len("print('hello')\n"))
        read = self.workspaces.read_file(workspace.workspace_id, 1, "src/main.py")
        self.assertIn("hello", read.content)
        listed = self.workspaces.list_files(workspace.workspace_id, 1)
        self.assertTrue(any(item.path == "src/main.py" for item in listed))
        found = self.workspaces.search(workspace.workspace_id, 1, "hello")
        self.assertTrue(any(result.path == "src/main.py" for result in found))
        with self.assertRaises(ValidationError):
            self.workspaces.read_file(workspace.workspace_id, 1, "../escape")
        outside = self.root / "outside.txt"
        outside.write_text("secret")
        link = Path(workspace.root) / "link.txt"
        link.symlink_to(outside)
        with self.assertRaises(ValidationError):
            self.workspaces.read_file(workspace.workspace_id, 1, "link.txt")
        self.assertTrue(self.workspaces.delete_file(
            workspace.workspace_id, 1, "src/main.py"
        ))

    def test_workspace_access_grants(self):
        workspace = self._workspace(1)
        self.workspaces.write_file(workspace.workspace_id, 1, "notes.txt", "hello")
        with self.assertRaises(NotFoundError):
            self.workspaces.read_file(workspace.workspace_id, 2, "notes.txt")
        grant = self.workspaces.grant(workspace.workspace_id, 1, 2, "read")
        self.assertEqual(len(self.workspaces.list_grants(workspace.workspace_id, 1)), 1)
        self.assertIn(workspace.workspace_id, [
            item.workspace_id for item in self.workspaces.list_for_user(2)
        ])
        self.assertEqual(
            self.workspaces.read_file(workspace.workspace_id, 2, "notes.txt").content,
            "hello",
        )
        with self.assertRaises(ForbiddenError):
            self.workspaces.write_file(workspace.workspace_id, 2, "notes.txt", "changed")
        self.workspaces.grant(workspace.workspace_id, 1, 2, "write")
        grants = self.workspaces.list_grants(workspace.workspace_id, 1)
        self.assertTrue(self.workspaces.revoke_grant(
            workspace.workspace_id, 1, grants[0].grant_id
        ))

    def test_sandbox_file_ops(self):
        _, sandbox = self._sandbox()
        self.sandboxes.write_file(sandbox.sandbox_id, 1, "notes/todo.txt", "task")
        self.assertEqual(
            self.sandboxes.read_file(sandbox.sandbox_id, 1, "notes/todo.txt").content,
            "task",
        )
        self.assertTrue(self.sandboxes.list_files(sandbox.sandbox_id, 1))
        self.assertTrue(self.sandboxes.delete_file(
            sandbox.sandbox_id, 1, "notes/todo.txt"
        ))
        with self.assertRaises(ValidationError):
            self.sandboxes.read_file(sandbox.sandbox_id, 1, "../escape")

    def test_unavailable_backend(self):
        settings = _settings(self.root, sandbox_backend="nonexistent")
        sandboxes = SandboxService(self.store, self.workspaces, settings)
        workspace = self._workspace()
        with self.assertRaises(UnavailableError):
            sandboxes.create(workspace.workspace_id, 1)

    def test_storage_metadata_upload_and_health(self):
        payload = b"\x00binary\xff"
        obj = self.storage.put("blob.bin", payload, "application/octet-stream", 1)
        self.assertEqual(self.storage.read(obj.object_id, 1), payload)
        metadata = self.storage.metadata(obj.object_id, 1)
        self.assertEqual(metadata.key, "blob.bin")
        self.assertEqual(metadata.size, len(payload))
        self.assertEqual(self.storage.health()["status"], "ok")
        usage = self.storage.usage(1)
        self.assertEqual(usage.objects, 1)
        self.assertEqual(usage.bytes, len(payload))
        self.assertGreater(usage.quota, 0)

    @unittest.skipUnless(os.environ.get("VIRA_TEST_S3"), "set VIRA_TEST_S3 to validate S3")
    def test_s3_live_validation(self):
        settings = ServerSettings(
            data_dir=self.root / "s3-data",
            storage_backend="s3",
            s3_bucket=os.environ["VIRA_TEST_S3_BUCKET"],
            s3_endpoint=os.environ.get("VIRA_TEST_S3_ENDPOINT", ""),
            s3_access_key=os.environ.get("VIRA_TEST_S3_ACCESS_KEY", ""),
            s3_secret_key=os.environ.get("VIRA_TEST_S3_SECRET_KEY", ""),
        )
        from vira_server.execution.service import S3Storage

        storage = S3Storage(self.store, settings)
        self.assertEqual(storage.health()["status"], "ok")


class ExecutionParityApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = _settings(self.root)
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

    def test_workspace_files_search_and_grants(self):
        workspace = self.client.post("/api/v1/workspaces", json={"name": "Project"})
        workspace_id = workspace.json()["workspace_id"]
        written = self.client.put(f"/api/v1/workspaces/{workspace_id}/file", json={
            "path": "docs/readme.md",
            "content": "knowledge base",
        })
        self.assertEqual(written.status_code, 200)
        read = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/file",
            params={"path": "docs/readme.md"},
        )
        self.assertEqual(read.json()["content"], "knowledge base")
        listed = self.client.get(f"/api/v1/workspaces/{workspace_id}/files")
        self.assertTrue(listed.json())
        search = self.client.get(
            f"/api/v1/workspaces/{workspace_id}/search",
            params={"query": "knowledge"},
        )
        self.assertTrue(search.json())
        grant = self.client.post(f"/api/v1/workspaces/{workspace_id}/grants", json={
            "user_id": 2, "role": "read",
        })
        self.assertEqual(grant.status_code, 200)
        self.assertTrue(self.client.get(
            f"/api/v1/workspaces/{workspace_id}/grants"
        ).json())
        self.assertTrue(self.client.delete(
            f"/api/v1/workspaces/{workspace_id}/grants/{grant.json()['grant_id']}"
        ).json()["revoked"])

    def test_sandbox_jobs_stream_cancel_and_files(self):
        workspace = self.client.post("/api/v1/workspaces", json={"name": "Project"})
        sandbox = self.client.post(
            f"/api/v1/workspaces/{workspace.json()['workspace_id']}/sandboxes"
        )
        sandbox_id = sandbox.json()["sandbox_id"]
        written = self.client.put(f"/api/v1/sandboxes/{sandbox_id}/file", json={
            "path": "note.txt", "content": "hello",
        })
        self.assertEqual(written.status_code, 200)
        self.assertEqual(self.client.get(
            f"/api/v1/sandboxes/{sandbox_id}/file",
            params={"path": "note.txt"},
        ).json()["content"], "hello")
        started = self.client.post(f"/api/v1/sandboxes/{sandbox_id}/jobs", json={
            "command": "echo streamed",
        })
        job_id = started.json()["job_id"]
        streamed = self.client.get(f"/api/v1/sandboxes/jobs/{job_id}/stream")
        self.assertEqual(streamed.status_code, 200)
        self.assertIn("streamed", streamed.text)
        self.assertEqual(
            self.client.get(f"/api/v1/sandboxes/jobs/{job_id}").status_code,
            200,
        )
        cancelled = self.client.post(f"/api/v1/sandboxes/{sandbox_id}/jobs", json={
            "command": "sleep 10",
        })
        self.assertEqual(self.client.post(
            f"/api/v1/sandboxes/jobs/{cancelled.json()['job_id']}/cancel"
        ).status_code, 200)

    def test_storage_upload_download_metadata_and_health(self):
        payload = base64.b64encode(b"binary payload").decode()
        uploaded = self.client.post("/api/v1/storage/objects/upload", json={
            "key": "payload.bin",
            "content_base64": payload,
            "content_type": "application/octet-stream",
        })
        self.assertEqual(uploaded.status_code, 200)
        object_id = uploaded.json()["object_id"]
        metadata = self.client.get(f"/api/v1/storage/objects/{object_id}/metadata")
        self.assertEqual(metadata.json()["key"], "payload.bin")
        download = self.client.get(f"/api/v1/storage/objects/{object_id}/download")
        self.assertEqual(download.content, b"binary payload")
        self.assertIn("attachment", download.headers["content-disposition"])
        self.assertEqual(self.client.get("/api/v1/storage/health").json()["status"], "ok")

    def test_unavailable_backend_returns_503(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = _settings(Path(tmp), sandbox_backend="nonexistent")
            with TestClient(create_app(settings)) as client:
                client.post("/api/v1/auth/setup", json={
                    "username": "admin", "password": "password123",
                })
                client.post("/api/v1/auth/login", json={
                    "username": "admin", "password": "password123",
                })
                workspace = client.post("/api/v1/workspaces", json={"name": "Project"})
                response = client.post(
                    f"/api/v1/workspaces/{workspace.json()['workspace_id']}/sandboxes"
                )
            self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
