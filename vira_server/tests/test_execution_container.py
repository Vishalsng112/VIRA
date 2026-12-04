"""Container-level sandbox and storage tests, gated by an explicit image."""

from __future__ import annotations

import os
import subprocess
import unittest


def _image() -> str:
    return os.environ.get("VIRA_TEST_CONTAINER_IMAGE", "")


@unittest.skipUnless(_image(), "set VIRA_TEST_CONTAINER_IMAGE to run container tests")
class ExecutionContainerTests(unittest.TestCase):
    def _docker(self, *arguments: str, options: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                "docker", "run", "--rm", *options,
                "--entrypoint", arguments[0], _image(), *arguments[1:],
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    def test_bubblewrap_runs_inside_image(self):
        result = self._docker(
            "bwrap",
            "--die-with-parent",
            "--unshare-pid",
            "--ro-bind",
            "/usr",
            "/usr",
            "--ro-bind",
            "/bin",
            "/bin",
            "--ro-bind",
            "/lib",
            "/lib",
            "--ro-bind",
            "/lib64",
            "/lib64",
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--tmpfs",
            "/tmp",
            "--",
            "/bin/sh",
            "-c",
            "echo container-sandbox-ok",
            options=(
                "--user", "0",
                "--cap-add", "SYS_ADMIN",
                "--cap-add", "NET_ADMIN",
                "--security-opt", "seccomp=unconfined",
                "--security-opt", "apparmor=unconfined",
            ),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("container-sandbox-ok", result.stdout)

    def test_storage_root_is_writable(self):
        script = (
            "from pathlib import Path; "
            "path = Path('/storage/container-check.txt'); "
            "path.write_text('storage-ok'); "
            "print(path.read_text())"
        )
        result = self._docker("python", "-c", script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("storage-ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
