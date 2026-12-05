"""Frozen contract tests for the public /app/v1 and /admin/v1 client API."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.platform.settings import ServerSettings

ROOT = Path(__file__).resolve().parent
CONTRACTS = ROOT / "contracts"


class ClientApiContractTests(unittest.TestCase):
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
        response = self.client.post("/app/v1/auth/login", json={
            "username": "admin", "password": "password123",
        })
        self.assertEqual(response.status_code, 200)
        self.token = response.json()["access_token"]
        self.headers = {"authorization": f"Bearer {self.token}"}

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_public_paths_match_snapshot(self):
        expected = json.loads(
            (CONTRACTS / "app_v1_paths.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(ServerSettings(data_dir=Path(tmp)))
            paths = sorted(
                path for path in app.openapi()["paths"]
                if path.startswith(("/app/v1", "/admin/v1"))
            )
        self.assertEqual(paths, expected)

    def test_frozen_openapi_document_matches_runtime(self):
        frozen = json.loads(
            (ROOT.parents[1] / "docs" / "reference" / "openapi-app-v1.json")
            .read_text(encoding="utf-8")
        )
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(ServerSettings(data_dir=Path(tmp)))
            runtime = set(app.openapi()["paths"])
        self.assertEqual(set(frozen["paths"]), {
            path for path in runtime
            if path.startswith(("/app/v1", "/admin/v1"))
        })
        self.assertEqual(frozen["info"]["version"], "1.0.0")

    def test_login_and_me_contract(self):
        payload = self.client.get("/app/v1/auth/me", headers=self.headers).json()
        self.assertEqual(payload["username"], "admin")
        self.assertIn("admin", payload["roles"])
        self.assertIn("organization_ids", payload)

    def test_bootstrap_contract(self):
        response = self.client.get("/app/v1/bootstrap", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        for key in ("server", "user", "agents", "workspaces", "models", "capabilities"):
            self.assertIn(key, payload)
        self.assertEqual(payload["server"]["protocol"], "app-v1")
        self.assertTrue(payload["capabilities"]["chat"])
        self.assertTrue(payload["capabilities"]["admin"])

    def test_list_envelope_and_cursor(self):
        for index in range(3):
            self.client.post(
                "/app/v1/conversations",
                headers=self.headers,
                json={"title": f"c-{index}"},
            )
        first = self.client.get(
            "/app/v1/conversations?limit=2", headers=self.headers).json()
        self.assertIn("items", first)
        self.assertEqual(len(first["items"]), 2)
        self.assertIsNotNone(first["next_cursor"])
        second = self.client.get(
            f"/app/v1/conversations?limit=2&cursor={first['next_cursor']}",
            headers=self.headers,
        ).json()
        self.assertEqual(len(second["items"]), 1)
        self.assertIsNone(second["next_cursor"])

    def test_error_envelope(self):
        response = self.client.get(
            "/app/v1/conversations/missing", headers=self.headers)
        self.assertEqual(response.status_code, 404)
        payload = response.json()
        self.assertIn("error", payload)
        self.assertEqual(payload["error"]["code"], "not_found.resource")
        self.assertIn("correlation_id", payload["error"])

    def test_unauthenticated_request_is_rejected(self):
        self.client.cookies.clear()
        response = self.client.get("/app/v1/bootstrap")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "auth.invalid")

    def test_non_admin_cannot_reach_admin_surface(self):
        created = self.client.post("/api/v1/admin/users", json={
            "username": "member", "password": "password123", "role": "user",
        })
        self.assertEqual(created.status_code, 200)
        login = self.client.post("/app/v1/auth/login", json={
            "username": "member", "password": "password123",
        })
        member = login.json()["access_token"]
        member_headers = {"authorization": f"Bearer {member}"}
        response = self.client.get("/admin/v1/users", headers=member_headers)
        self.assertEqual(response.status_code, 403)

        default_before = self.client.get(
            "/app/v1/models", headers=self.headers).json()["default_model"]
        selected = self.client.post(
            "/app/v1/models/select",
            headers=member_headers,
            json={"provider": "echo", "model": "echo"},
        )
        self.assertEqual(selected.status_code, 403)
        self.assertEqual(
            selected.json()["error"]["code"],
            "forbidden.action",
        )
        default_after = self.client.get(
            "/app/v1/models", headers=self.headers).json()["default_model"]
        self.assertEqual(default_before, default_after)

    def test_workspace_environment_and_file_contract(self):
        created = self.client.post(
            "/app/v1/workspaces",
            headers=self.headers,
            json={"name": "Contract"},
        )
        self.assertEqual(created.status_code, 200)
        workspace_id = created.json()["workspace_id"]
        self.assertIn("environment", created.json())
        self.assertEqual(created.json()["environment"]["state"], "stopped")
        written = self.client.put(
            f"/app/v1/workspaces/{workspace_id}/file",
            headers=self.headers,
            json={"path": "hello.txt", "content": "hello"},
        )
        self.assertEqual(written.status_code, 200)
        read = self.client.get(
            f"/app/v1/workspaces/{workspace_id}/file?path=hello.txt",
            headers=self.headers,
        )
        self.assertEqual(read.json()["content"], "hello")
        files = self.client.get(
            f"/app/v1/workspaces/{workspace_id}/files",
            headers=self.headers,
        ).json()
        self.assertTrue(any(item["path"] == "hello.txt" for item in files["items"]))
        snapshots = self.client.get(
            f"/app/v1/workspaces/{workspace_id}/environment/snapshots",
            headers=self.headers,
        )
        self.assertEqual(snapshots.status_code, 200)
        self.assertIn("items", snapshots.json())


if __name__ == "__main__":
    unittest.main()
