"""HTTP edge composition: one route plane and one error contract."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira.core import errors
from vira.api.app import create_app
from vira.api.route_plane import build_route_plane
from vira.identity.auth import database


class _Config:
    def get(self, key, default=None):
        return default

    def get_all(self):
        return {}

    def set(self, key, value):
        pass

    def save(self, value):
        pass


class _Bus:
    def subscribe_all(self, callback):
        return "sub"

    def unsubscribe_all(self, callback):
        return True


class _Metrics:
    def record_error(self, *args, **kwargs):
        pass

    def increment_counter(self, *args, **kwargs):
        pass

    def observe_histogram(self, *args, **kwargs):
        pass


class _Kernel:
    config_manager = _Config()
    event_bus = _Bus()
    metrics_manager = _Metrics()
    local_device = None
    device_service = None
    ingestion_service = None

    def is_running(self):
        return True


class HttpEdgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db_path = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "http-edge.sqlite3"
        self.kernel = _Kernel()
        self.app = create_app(self.kernel)
        self.client = TestClient(self.app)

    def tearDown(self):
        database.DB_PATH = self.old_db_path
        self.tmp.cleanup()

    def test_route_plane_is_built_when_kernel_has_none(self):
        providers = build_route_plane(self.kernel)
        ids = [provider.manifest.id for provider in providers]
        prefixes = [provider.manifest.routes[0].prefix for provider in providers]
        self.assertGreaterEqual(len(providers), 26)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(prefixes), len(set(prefixes)))
        self.assertIn("/api/v1/kernel/conformance",
                      self.client.get("/openapi.json").json()["paths"])

    def test_correlation_id_is_echoed(self):
        response = self.client.get(
            "/livez", headers={"X-Correlation-ID": "edge-test-1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Correlation-ID"], "edge-test-1")

    def test_vira_error_uses_the_contract_body(self):
        @self.app.get("/_test/error")
        async def _error():
            raise errors.NotFound("missing thing")

        response = TestClient(self.app).get(
            "/_test/error", headers={"X-Correlation-ID": "edge-test-2"})
        self.assertEqual(response.status_code, 404)
        body = response.json()
        self.assertEqual(body["detail"], "missing thing")
        self.assertEqual(body["error"]["code"], "not_found")
        self.assertEqual(body["error"]["message"], "missing thing")
        self.assertEqual(body["error"]["correlation_id"], "edge-test-2")


if __name__ == "__main__":
    unittest.main()
