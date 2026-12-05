"""API application and container-facing health tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from vira_server.api import __main__ as api_main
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

    def test_error_envelope_and_correlation(self):
        with TestClient(create_app(self.settings)) as client:
            validation = client.post("/api/v1/auth/login", json={})
            unknown = client.get("/api/v1/does-not-exist")
            method = client.get("/api/v1/auth/login")
            for response, status, code in (
                (validation, 422, "validation.invalid"),
                (unknown, 404, "http.404"),
                (method, 405, "http.405"),
            ):
                with self.subTest(code=code):
                    self.assertEqual(response.status_code, status)
                    payload = response.json()["error"]
                    self.assertEqual(payload["code"], code)
                    self.assertEqual(
                        payload["correlation_id"],
                        response.headers["x-correlation-id"],
                    )
                    self.assertEqual(response.headers["x-frame-options"], "DENY")

    def test_vira_and_unexpected_errors_use_the_envelope(self):
        with TestClient(
            create_app(self.settings),
            raise_server_exceptions=False,
        ) as client:
            client.post("/api/v1/auth/setup", json={
                "username": "admin",
                "password": "password123",
            })
            client.post("/api/v1/auth/login", json={
                "username": "admin",
                "password": "password123",
            })
            vira = client.get("/api/v1/jobs/not-found")
            self.assertEqual(vira.status_code, 404)
            self.assertEqual(vira.json()["error"]["code"], "not_found.resource")
            self.assertEqual(
                vira.json()["error"]["correlation_id"],
                vira.headers["x-correlation-id"],
            )
            unexpected = client.post("/api/v1/agents/profiles", json={
                "name": "bad-agent",
                "max_steps": "not-an-integer",
            })
            self.assertEqual(unexpected.status_code, 500)
            self.assertEqual(unexpected.json()["error"]["code"], "internal.error")
            self.assertEqual(
                unexpected.json()["error"]["correlation_id"],
                unexpected.headers["x-correlation-id"],
            )
            self.assertEqual(unexpected.headers["x-frame-options"], "DENY")

    def test_database_constraint_maps_to_conflict_envelope(self):
        with TestClient(create_app(self.settings)) as client:
            client.post("/api/v1/auth/setup", json={
                "username": "admin",
                "password": "password123",
            })
            client.post("/api/v1/auth/login", json={
                "username": "admin",
                "password": "password123",
            })
            first = client.post("/api/v1/organizations", json={
                "name": "Duplicate Org",
                "slug": "duplicate-org",
            })
            self.assertEqual(first.status_code, 200)
            duplicate = client.post("/api/v1/organizations", json={
                "name": "Duplicate Org",
                "slug": "duplicate-org",
            })
            self.assertEqual(duplicate.status_code, 409)
            self.assertEqual(
                duplicate.json()["error"]["code"],
                "conflict.state",
            )
            self.assertEqual(
                duplicate.json()["error"]["correlation_id"],
                duplicate.headers["x-correlation-id"],
            )

    def test_entrypoint_wires_logging_flags(self):
        settings = ServerSettings(
            data_dir=Path(self.tmp.name),
            log_json=True,
            access_log=False,
            uvicorn_log_level="debug",
        )
        with (
            mock.patch.object(api_main, "load_settings", return_value=settings),
            mock.patch.object(api_main, "create_app"),
            mock.patch.object(api_main, "configure_logging") as configure,
            mock.patch.object(api_main.uvicorn, "run") as run,
        ):
            api_main.main([])
        configure.assert_called_once_with(settings.log_level, json_logs=True)
        kwargs = run.call_args.kwargs
        self.assertFalse(kwargs["access_log"])
        self.assertEqual(kwargs["log_level"], "debug")
        self.assertFalse(kwargs["proxy_headers"])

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
