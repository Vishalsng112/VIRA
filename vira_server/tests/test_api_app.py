"""API application and container-facing health tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.platform.settings import ServerSettings


class ApiAppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_kernel_wires_event_authorizer(self):
        app = create_app(self.settings)
        self.assertIsNotNone(app.state.host.platform.events.authorizer)
        self.assertIsNotNone(app.state.host.platform.event_audit)

    def test_livez(self):
        with TestClient(create_app(self.settings)) as client:
            response = client.get("/livez")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_system_health(self):
        with TestClient(create_app(self.settings)) as client:
            response = client.get("/api/v1/system/health")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["state"], "healthy")
        self.assertTrue(payload["database"])

    def test_event_metrics(self):
        with TestClient(create_app(self.settings)) as client:
            response = client.get("/api/v1/system/events/metrics")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn("published", payload)
        self.assertIn("failed", payload)
        self.assertIn("last_lag_seconds", payload)

    def test_request_metrics(self):
        with TestClient(create_app(self.settings)) as client:
            client.get("/livez")
            response = client.get("/api/v1/system/metrics")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertGreaterEqual(payload["counters"]["http.requests"], 1)
        self.assertIn("events", payload)

    def test_openapi(self):
        with TestClient(create_app(self.settings)) as client:
            response = client.get("/openapi.json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("/livez", response.json()["paths"])

    def test_interactive_docs_disabled_by_default(self):
        with TestClient(create_app(self.settings)) as client:
            docs = client.get("/docs")
            redoc = client.get("/redoc")
            openapi = client.get("/openapi.json")
        self.assertEqual(docs.status_code, 404)
        self.assertEqual(redoc.status_code, 404)
        self.assertEqual(openapi.status_code, 200)

    def test_interactive_docs_enabled_by_setting(self):
        settings = ServerSettings(
            data_dir=Path(self.tmp.name),
            api_docs_enabled=True,
        )
        with TestClient(create_app(settings)) as client:
            docs = client.get("/docs")
            redoc = client.get("/redoc")
        self.assertEqual(docs.status_code, 200)
        self.assertEqual(redoc.status_code, 200)


if __name__ == "__main__":
    unittest.main()
