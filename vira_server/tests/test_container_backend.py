"""Container sandbox backend tests with a mocked Docker SDK client."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vira_server.execution.sandbox import ContainerBackend
from vira_server.platform.settings import ServerSettings


class FakeContainer:
    id = "container-id"

    def __init__(self):
        self.removed = False
        self.attrs: dict = {}

    def remove(self, force=False):
        self.removed = True


class FakeApi:
    def exec_create(self, container_id, command, workdir, tty):
        self.command = command
        return {"Id": "exec-id"}

    def exec_start(self, exec_id, stream):
        return [b"ok\n"]

    def exec_inspect(self, exec_id):
        return {"ExitCode": 0}


class FakeContainers:
    def __init__(self):
        self.container = FakeContainer()

    def run(self, *args, **kwargs):
        self.run_args = (args, kwargs)
        return self.container

    def get(self, container_id):
        return self.container

    def list(self):
        return [self.container]


class FakeClient:
    def __init__(self):
        self.containers = FakeContainers()
        self.api = FakeApi()
        self.pinged = False

    def ping(self):
        self.pinged = True


class ContainerBackendTests(unittest.TestCase):
    def test_prepare_execute_and_cleanup(self):
        backend = ContainerBackend(
            runtime="docker",
            image="python:3.12-slim",
        )
        client = FakeClient()
        with mock.patch.object(backend, "_client", return_value=client):
            self.assertTrue(backend.available())
            container_id = backend.prepare(
                "sandbox-1234567890", "/tmp/workspace", ServerSettings())
            self.assertEqual(container_id, "container-id")
            chunks = []
            output, code, truncated = backend.execute(
                "echo ok",
                container_id,
                timeout=30,
                max_bytes=1000,
                sink=chunks.append,
            )
            self.assertEqual(output, "ok\n")
            self.assertEqual(chunks, ["ok\n"])
            self.assertEqual(code, 0)
            self.assertFalse(truncated)
            backend.cleanup(container_id)
        self.assertTrue(client.containers.container.removed)
        self.assertEqual(client.api.command, ["/bin/sh", "-lc", "echo ok"])

    def test_prepare_maps_container_volume_to_host_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            workspace_root = base / "workspaces"
            root = workspace_root / "1" / "workspace-id"
            root.mkdir(parents=True)
            host_source = base / "host-workspaces"
            client = FakeClient()
            client.containers.container.attrs = {
                "Mounts": [{
                    "Destination": str(workspace_root),
                    "Source": str(host_source),
                }],
            }
            backend = ContainerBackend(image="python:3.12-slim")
            settings = ServerSettings(
                data_dir=base / "data",
                workspace_root=workspace_root,
            )
            with (
                mock.patch.object(backend, "_client", return_value=client),
                mock.patch(
                    "vira_server.execution.sandbox.socket.gethostname",
                    return_value="server-container",
                ),
            ):
                backend.prepare("sandbox-123456", str(root), settings)
            volumes = client.containers.run_args[1]["volumes"]
            self.assertIn(
                str(host_source / "1" / "workspace-id"),
                volumes,
            )

    def test_prepare_falls_back_to_container_list_for_host_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            workspace_root = base / "workspaces"
            root = workspace_root / "1" / "workspace-id"
            root.mkdir(parents=True)
            host_source = base / "host-workspaces"
            client = FakeClient()
            client.containers.container.attrs = {
                "Mounts": [{
                    "Destination": str(workspace_root),
                    "Source": str(host_source),
                }],
            }
            backend = ContainerBackend(image="python:3.12-slim")
            settings = ServerSettings(
                data_dir=base / "data",
                workspace_root=workspace_root,
            )
            with (
                mock.patch.object(backend, "_client", return_value=client),
                mock.patch.object(
                    client.containers,
                    "get",
                    side_effect=KeyError("hostname not found"),
                ),
            ):
                backend.prepare("sandbox-123456", str(root), settings)
            volumes = client.containers.run_args[1]["volumes"]
            self.assertIn(
                str(host_source / "1" / "workspace-id"),
                volumes,
            )


@unittest.skipUnless(
    shutil.which("docker")
    and subprocess.run(
        ["docker", "image", "inspect", "python:3.12-slim"],
        capture_output=True,
    ).returncode == 0,
    "docker or python:3.12-slim image is unavailable",
)
class RealContainerTests(unittest.TestCase):
    def test_container_executes_against_workspace_bind(self):
        backend = ContainerBackend(image="python:3.12-slim")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "hello.txt").write_text("container-root")
            container_id = backend.prepare(
                "integration-sandbox", str(root), ServerSettings())
            try:
                chunks = []
                output, code, truncated = backend.execute(
                    "cat hello.txt; pwd",
                    container_id,
                    timeout=30,
                    max_bytes=4096,
                    sink=chunks.append,
                )
            finally:
                backend.cleanup(container_id)
        self.assertEqual(code, 0)
        self.assertIn("container-root", output)
        self.assertIn("/workspace", output)
        self.assertFalse(truncated)
        self.assertTrue(chunks)

if __name__ == "__main__":
    unittest.main()
