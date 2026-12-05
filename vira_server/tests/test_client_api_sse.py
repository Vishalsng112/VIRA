"""SSE contract tests for the public client run stream."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.platform.settings import ServerSettings


class ClientApiSseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(
            data_dir=Path(self.tmp.name),
            workspace_root=Path(self.tmp.name) / "workspaces",
            storage_root=Path(self.tmp.name) / "storage",
        )
        self.context = TestClient(create_app(self.settings))
        self.client = self.context.__enter__()
        self.client.post("/api/v1/auth/setup", json={
            "username": "admin", "password": "password123",
        })
        login = self.client.post("/app/v1/auth/login", json={
            "username": "admin", "password": "password123",
        })
        self.headers = {
            "authorization": f"Bearer {login.json()['access_token']}",
        }
        conversation = self.client.post(
            "/app/v1/conversations",
            headers=self.headers,
            json={"title": "stream"},
        ).json()
        receipt = self.client.post(
            f"/app/v1/conversations/{conversation['conversation_id']}/messages",
            headers=self.headers,
            json={"content": "hello stream"},
        ).json()
        self.run_id = receipt["run_id"]

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_stream_has_typed_events_and_terminal_state(self):
        response = self.client.get(
            f"/app/v1/runs/{self.run_id}/stream", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        text = response.text
        self.assertIn("event: run.started", text)
        self.assertIn("event: assistant.delta", text)
        self.assertIn("event: run.finished", text)
        self.assertIn(f'"run_id": "{self.run_id}"', text)
        self.assertIn("id: 1", text)

    def test_last_event_id_resumes_without_replay(self):
        response = self.client.get(
            f"/app/v1/runs/{self.run_id}/stream",
            headers={**self.headers, "Last-Event-ID": "3"},
        )
        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertNotIn("id: 1\n", text)
        self.assertNotIn("id: 3\n", text)
        self.assertIn("id: 4", text)
        self.assertIn("event: run.finished", text)

    def test_unknown_run_returns_error_envelope(self):
        response = self.client.get(
            "/app/v1/runs/missing/stream", headers=self.headers)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "not_found.resource")

    def test_stream_requires_authentication(self):
        self.client.cookies.clear()
        response = self.client.get(f"/app/v1/runs/{self.run_id}/stream")
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
