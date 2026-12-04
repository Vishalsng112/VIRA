"""Environment-gated live provider, storage and sandbox validation."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from vira_server.api.persistence import (
    apply_migrations,
    build_ownership_registry,
    database_from_settings,
)
from vira_server.execution.service import S3Storage
from vira_server.execution.store import ExecutionStore
from vira_server.integrations.contracts import LLMMessage, LLMRequest, LLMRole
from vira_server.integrations.providers import OpenAICompatibleProvider
from vira_server.platform.settings import ServerSettings


class LiveProviderTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(
        os.getenv("VIRA_TEST_OPENAI_BASE_URL") and os.getenv("VIRA_TEST_OPENAI_MODEL"),
        "set VIRA_TEST_OPENAI_BASE_URL and VIRA_TEST_OPENAI_MODEL",
    )
    async def test_openai_compatible_provider(self):
        provider = OpenAICompatibleProvider(
            os.environ["VIRA_TEST_OPENAI_BASE_URL"],
            os.getenv("VIRA_TEST_OPENAI_API_KEY", ""),
        )
        response = await provider.chat(LLMRequest(
            model=os.environ["VIRA_TEST_OPENAI_MODEL"],
            messages=[LLMMessage(role=LLMRole.USER, content="Reply with OK")],
            max_tokens=16,
        ))
        self.assertTrue(response.text)


class LiveStorageTests(unittest.TestCase):
    @unittest.skipUnless(
        os.getenv("VIRA_TEST_S3_BUCKET") and importlib.util.find_spec("boto3") is not None,
        "set VIRA_TEST_S3_BUCKET and install boto3",
    )
    def test_s3_storage_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = ServerSettings(
                data_dir=Path(tmp),
                storage_backend="s3",
                s3_bucket=os.environ["VIRA_TEST_S3_BUCKET"],
                s3_endpoint=os.getenv("VIRA_TEST_S3_ENDPOINT", ""),
                s3_access_key=os.getenv("VIRA_TEST_S3_ACCESS_KEY", ""),
                s3_secret_key=os.getenv("VIRA_TEST_S3_SECRET_KEY", ""),
            )
            apply_migrations(settings)
            database = database_from_settings(settings)
            store = ExecutionStore(database, build_ownership_registry())
            storage = S3Storage(store, settings)
            obj = storage.put("live-test.txt", b"live", "text/plain", 1)
            self.assertEqual(storage.read(obj.object_id, 1), b"live")
            self.assertTrue(storage.delete(obj.object_id, 1))


class LiveSandboxTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("bwrap"), "bubblewrap is not installed")
    def test_bubblewrap_is_available(self):
        result = subprocess.run(
            ["bwrap", "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("bubblewrap", result.stdout.lower())
