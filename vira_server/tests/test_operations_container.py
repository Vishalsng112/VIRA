"""Multi-worker container test for durable job claiming."""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.operations.store import JobStore
from vira_server.platform.settings import ServerSettings


def _image() -> str:
    return os.environ.get("VIRA_TEST_CONTAINER_IMAGE", "")


@unittest.skipUnless(_image(), "set VIRA_TEST_CONTAINER_IMAGE to run container tests")
class MultiWorkerContainerTests(unittest.TestCase):
    def test_two_workers_process_each_job_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = ServerSettings(data_dir=Path(tmp))
            apply_migrations(settings)
            database = database_from_settings(settings)
            store = JobStore(database, build_ownership_registry())
            for index in range(20):
                store.enqueue("noop", {"index": index})
            command = [
                "docker", "run", "--rm",
                "-v", f"{tmp}:/data",
                "--entrypoint", "python",
                _image(),
                "-m", "vira_server.operations.worker",
            ]
            first = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            second = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    counts = store.count_by_status()
                    if counts.get("succeeded", 0) >= 20:
                        break
                    time.sleep(0.25)
            finally:
                first.terminate()
                second.terminate()
                first.wait(timeout=15)
                second.wait(timeout=15)
            counts = store.count_by_status()
            self.assertEqual(counts.get("succeeded", 0), 20)
            self.assertEqual(counts.get("running", 0), 0)
            self.assertEqual(counts.get("queued", 0), 0)


if __name__ == "__main__":
    unittest.main()
