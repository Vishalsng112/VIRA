"""Admin and audit API for scoped knowledge."""
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from vira.core import errors
from vira.api.routes.knowledge import build_knowledge_router
from vira.identity.auth import auth, database
from vira.identity.ports import UserPrincipal
from vira.knowledge import service


class KnowledgeAdminApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "knowledge-api.sqlite3"
        database.init_db()
        auth.create_admin("root", "rootpass1")
        self.user_id = database.get_user_by_username("root")["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def client(self, admin=True):
        principal = UserPrincipal(
            user_id=self.user_id if admin else 2,
            username="root" if admin else "guest",
            roles=("admin",) if admin else ("user",),
            session_id="session",
        )
        app = FastAPI()

        @app.exception_handler(errors.ViraError)
        async def vira_error(_request, exc):
            return JSONResponse(
                {"detail": exc.message, "error": {"code": exc.code}},
                status_code=exc.status_code)

        app.include_router(build_knowledge_router(lambda: principal))
        return TestClient(app)

    async def test_admin_can_write_and_list_system_knowledge(self):
        client = self.client(admin=True)
        response = client.post("/api/v1/knowledge/admin/system", json={
            "content": "This server uses SQLite.",
            "kind": "fact",
            "system_id": "server-1",
        })
        self.assertEqual(response.status_code, 201, response.text)
        listed = client.get("/api/v1/knowledge/admin/system",
                            params={"system_id": "server-1"})
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual([row["content"] for row in listed.json()["items"]],
                         ["This server uses SQLite."])

    async def test_non_admin_cannot_use_admin_knowledge_routes(self):
        client = self.client(admin=False)
        response = client.get("/api/v1/knowledge/admin/system",
                              params={"system_id": "server-1"})
        self.assertEqual(response.status_code, 403)
        response = client.post("/api/v1/knowledge/admin/consolidate", json={})
        self.assertEqual(response.status_code, 403)

    async def test_item_feedback_route(self):
        item = await service.write(
            "Feedback target.", user_id=self.user_id,
            requested_by_user=True)
        client = self.client(admin=True)
        response = client.post(
            f"/api/v1/knowledge/items/{item['id']}/feedback",
            json={"useful": True, "note": "helped"})
        self.assertEqual(response.status_code, 200, response.text)
        stored = service.get_store().get(item["id"])
        self.assertEqual(stored["feedback"], "useful")

    async def test_admin_can_run_consolidation_and_read_audit(self):
        item = await service.write(
            "Repeated operational fact.", user_id=self.user_id,
            agent_role="ops", confidence=0.99,
            metadata={"confirmations": 4})
        client = self.client(admin=True)
        response = client.post("/api/v1/knowledge/admin/consolidate", json={
            "system_id": "server-1",
            "target_scope": "global",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["promoted"], 1)
        audit = client.get("/api/v1/knowledge/admin/audit",
                           params={"item_id": item["id"]})
        self.assertEqual(audit.status_code, 200, audit.text)
        self.assertTrue(audit.json()["events"])

    async def test_admin_overview_reports_layers(self):
        await service.write(
            "Overview fact.", user_id=self.user_id, requested_by_user=True)
        database.store_memory(self.user_id, "Memory preference",
                              memory_type="preference")
        client = self.client(admin=True)
        response = client.get("/api/v1/knowledge/admin/overview")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertIn("knowledge", payload)
        self.assertIn("memory", payload)
        self.assertIn("mailbox", payload)
        self.assertGreaterEqual(payload["knowledge"]["total"], 1)
        self.assertGreaterEqual(payload["memory"]["total"], 1)
        denied = self.client(admin=False).get(
            "/api/v1/knowledge/admin/overview")
        self.assertEqual(denied.status_code, 403)

    async def test_admin_retrieval_health(self):
        client = self.client(admin=True)
        response = client.get("/api/v1/knowledge/admin/retrieval-health")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["provider"], "hash")
        self.assertTrue(payload["ok"])
        self.assertGreater(payload["dimensions"], 0)
        self.assertIn("latency_ms", payload)
        denied = self.client(admin=False).get(
            "/api/v1/knowledge/admin/retrieval-health")
        self.assertEqual(denied.status_code, 403)

    async def test_admin_can_queue_embedding_reindex(self):
        client = self.client(admin=True)
        response = client.post(
            "/api/v1/knowledge/admin/reindex-embeddings",
            json={"scope": "all", "batch_size": 10})
        self.assertEqual(response.status_code, 202, response.text)
        payload = response.json()
        self.assertTrue(payload["queued"])
        self.assertTrue(payload["job_id"])
        self.assertIn("memory_embeddings", payload["inventory"])
        denied = self.client(admin=False).post(
            "/api/v1/knowledge/admin/reindex-embeddings", json={"scope": "all"})
        self.assertEqual(denied.status_code, 403)

    async def test_admin_embedding_audit(self):
        await service.write(
            "Audited knowledge.", user_id=self.user_id,
            requested_by_user=True)
        client = self.client(admin=True)
        response = client.get("/api/v1/knowledge/admin/embedding-audit")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertTrue(payload["ok"], payload)
        self.assertGreaterEqual(payload["knowledge_chunks"], 1)
        denied = self.client(admin=False).get(
            "/api/v1/knowledge/admin/embedding-audit")
        self.assertEqual(denied.status_code, 403)

    async def test_system_promotion_requires_admin_and_system_id(self):
        item = await service.write(
            "Promote me to system.", user_id=self.user_id,
            requested_by_user=True)
        admin = self.client(admin=True)
        missing = admin.post(
            f"/api/v1/knowledge/items/{item['id']}/promote",
            json={"target_scope": "system"})
        self.assertEqual(missing.status_code, 422)
        promoted = admin.post(
            f"/api/v1/knowledge/items/{item['id']}/promote",
            json={"target_scope": "system", "system_id": "server-1",
                  "force": True})
        self.assertEqual(promoted.status_code, 201, promoted.text)
        self.assertEqual(promoted.json()["scope"], "system")

        guest = self.client(admin=False)
        denied = guest.post(
            f"/api/v1/knowledge/items/{item['id']}/promote",
            json={"target_scope": "system", "system_id": "server-1"})
        self.assertEqual(denied.status_code, 403)


if __name__ == "__main__":
    unittest.main()
